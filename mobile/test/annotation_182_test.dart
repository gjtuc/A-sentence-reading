import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sentence_reading/api/annotation_plain.dart';
import 'package:sentence_reading/api/ai_ask_prompt_models.dart';
import 'package:sentence_reading/api/ai_ask_prompt_store.dart';
import 'package:sentence_reading/widgets/annotation_toolbar_sheet.dart';

void main() {
  test('annotationPlainForSentence strips cite markers', () {
    const raw = 'Hello world.<sup>1</sup>';
    final plain = annotationPlainForSentence(raw);
    expect(plain.contains('1'), isFalse);
    expect(plain.contains('Hello'), isTrue);
  });

  test('clampCharRange normalizes and rejects empty', () {
    expect(clampCharRange(5, 2, 10), [2, 5]);
    expect(clampCharRange(3, 3, 10), isNull);
    expect(clampCharRange(-2, 100, 5), [0, 5]);
  });

  test('textQuoteSelectorForRange exact substring', () {
    const plain = 'The catalytic activity was measured.';
    final sel = textQuoteSelectorForRange(plain, 4, 13);
    expect(sel['exact'], 'catalytic');
    expect(sel['type'], 'TextQuoteSelector');
  });

  test('charRangeFromSelectorExact finds needle', () {
    const plain = 'The catalytic activity was measured.';
    final sel = textQuoteSelectorForRange(plain, 4, 13);
    expect(charRangeFromSelectorExact(plain, sel), [4, 13]);
  });

  test('buildAiAskClipboard uses two blank lines', () {
    final s = buildAiAskClipboard(
      sentencePlain: 'That ant is small.',
      promptBody: '이 문장에 포함된 단어와 문법을 설명해줘.',
    );
    expect(s, 'That ant is small.\n\n\n이 문장에 포함된 단어와 문법을 설명해줘.');
  });

  test('seed once then delete does not reseed', () async {
    final store = MemoryAiAskPromptStore();
    final first = await loadAiAskPromptsEnsuringSeed(store);
    expect(first, hasLength(1));
    expect(first.first.body, kAiAskSeedPromptBody);
    await store.save([]);
    final again = await loadAiAskPromptsEnsuringSeed(store);
    expect(again, isEmpty);
  });

  test('wordRangeAt snaps to full word', () {
    const plain = 'The catalytic activity was measured.';
    expect(wordRangeAt(plain, 4), [4, 13]); // catalytic
    expect(wordRangeAt(plain, 6), [4, 13]);
    expect(wordRangeAt(plain, 3), [0, 3]); // space → The
  });

  test('wordSnappedSelection expands by words', () {
    const plain = 'The catalytic activity was measured.';
    final range = wordSnappedSelection(
      plain: plain,
      anchorStart: 4,
      anchorEnd: 13,
      extentIndex: 20, // inside activity
    );
    expect(range, [4, 22]); // catalytic activity
  });

  test('design/419: the question rides in the AI Mode address on one line', () {
    final uri = aiAskModeUri(
      sentencePlain: 'That ant\nis small.',
      promptBody: '  이 문장의\n문법을 설명해줘. ',
    )!;
    expect(uri.host, 'www.google.com');
    expect(uri.path, '/search');
    expect(uri.queryParameters['udm'], '50');
    expect(uri.queryParameters['q'], '"That ant is small." 이 문장의 문법을 설명해줘.');
    expect(aiAskModeUri(sentencePlain: 'x', promptBody: '  '), isNull);
    expect(
      aiAskModeUri(sentencePlain: 'word ' * 3000, promptBody: 'explain'),
      isNull,
      reason: 'too long for an address: the clipboard path takes it',
    );
  });

  test('design/419: a letter or Enter opens the question box, shortcuts do not', () {
    KeyEvent down(LogicalKeyboardKey key, PhysicalKeyboardKey phys, String? ch) =>
        KeyDownEvent(
          physicalKey: phys,
          logicalKey: key,
          character: ch,
          timeStamp: Duration.zero,
        );
    bool opens(KeyEvent e, {bool ctrl = false}) =>
        aiAskOpensOnKey(e, ctrl: ctrl, alt: false, meta: false);
    final g = down(LogicalKeyboardKey.keyG, PhysicalKeyboardKey.keyG, 'g');
    expect(opens(g), isTrue);
    expect(opens(g, ctrl: true), isFalse);
    expect(opens(down(LogicalKeyboardKey.enter, PhysicalKeyboardKey.enter, '\r')), isTrue);
    expect(opens(down(LogicalKeyboardKey.space, PhysicalKeyboardKey.space, ' ')), isFalse);
    expect(
      opens(down(LogicalKeyboardKey.arrowLeft, PhysicalKeyboardKey.arrowLeft, null)),
      isFalse,
    );
    expect(
      opens(KeyUpEvent(
        physicalKey: PhysicalKeyboardKey.keyG,
        logicalKey: LogicalKeyboardKey.keyG,
        timeStamp: Duration.zero,
      )),
      isFalse,
    );
  });

  test('design/433 neighbour sentence keeps its scripts, not its cites', () {
    const raw = 'Loading was 0.25 mg<sub>Pt</sub> cm<sup>\u22122</sup>.<sup>12</sup>';
    const style = TextStyle(fontSize: 20);
    final spans = annotationRichSpansForSentence(raw, style);
    expect(spans.whereType<WidgetSpan>().length, 2);
    expect(spans.map((s) => s.toPlainText()).join().contains('12'), isFalse);
  });

  testWidgets('design/434 figure dialog: steps shown, question or figure alone',
      (tester) async {
    final png = base64Decode(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    );
    FigureAiAsk? got;
    var closed = 0;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async {
            got = await showFigureAiAskDialog(
              context: context,
              image: png,
              promptStore: MemoryAiAskPromptStore(),
            );
            closed++;
          },
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('이 그림을 AI에게 묻기'), findsOneWidget);
    expect(find.textContaining('Ctrl+V'), findsOneWidget);
    expect(find.textContaining('Win+V'), findsOneWidget);
    await tester.tap(find.text('그림만 복사하고 AI 열기'));
    await tester.pumpAndSettle();
    expect(closed, 1);
    expect(got?.question, '');

    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '이 그림의 축을 설명해 줘');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(closed, 2);
    expect(got?.question, '이 그림의 축을 설명해 줘');
  });

  test('design/514 sentence preview keeps short text and trims middle of long text', () {
    expect(aiAskSentencePreview('The cat sat on the mat.'), 'The cat sat on the mat.');
    const longSentence =
        'Platinum nanoparticles encapsulated within hollow carbon nanospheres show durable electrocatalytic oxygen reduction activity.';
    final preview = aiAskSentencePreview(longSentence, maxChars: 64);
    expect(preview.length, lessThanOrEqualTo(64));
    expect(preview, contains(' … '));
    expect(preview, startsWith('Platinum'));
    expect(preview, endsWith('activity.'));
  });

  test('design/514 combineAiAskPrompt joins pinned prompt and question or sends pinned alone', () {
    expect(
      combineAiAskPrompt(pinnedPrompt: null, question: '  이 뜻이 뭐야?  '),
      '이 뜻이 뭐야?',
    );
    expect(
      combineAiAskPrompt(pinnedPrompt: '발표 연습 피드백해줘.', question: '   '),
      '발표 연습 피드백해줘.',
    );
    expect(
      combineAiAskPrompt(
        pinnedPrompt: '발표 연습 피드백해줘.',
        question: '개미는 작다.',
      ),
      '발표 연습 피드백해줘.\n\n개미는 작다.',
    );
  });

  testWidgets('design/514 pinning in prompt manage shows docked pill, combines or sends alone, and clears',
      (tester) async {
    final store = MemoryAiAskPromptStore(
      seeded: true,
      initial: const [
        AiAskPrompt(id: 'p1', body: '단어와 문법을 설명해줘.', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p2', body: '위 문장으로 발표 연습할게. 피드백해줘.', createdAt: '2026-12-01'),
      ],
    );
    final asked = <String?>[];
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async {
            final res = await showAiAskTypeDialog(
              context: context,
              sentencePlain:
                  'Platinum nanoparticles encapsulated within hollow carbon spheres show high catalytic activity.',
              promptStore: store,
            );
            asked.add(res);
          },
          child: const Text('open'),
        ),
      ),
    ));

    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_sentence_quote')), findsOneWidget);
    expect(find.byKey(const ValueKey('ai_ask_pinned_pill')), findsNothing);

    // Open prompt manage and pin p2.
    await tester.tap(find.text('관리'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('prompt_pin_p2')));
    await tester.pumpAndSettle();
    expect(await store.loadPinnedId(), 'p2');

    // Close manage sheet and see the docked pill above the input box.
    Navigator.of(tester.element(find.text('프롬프트 관리'))).pop();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_pinned_pill')), findsOneWidget);

    // Type live speech and send -> combined with pinned prompt.
    await tester.enterText(find.byType(TextField), '개미는 작다.');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    expect(asked.last, '위 문장으로 발표 연습할게. 피드백해줘.\n\n개미는 작다.');

    // Reopen -> pin stays active; pressing send with empty input sends pinned prompt alone.
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_pinned_pill')), findsOneWidget);
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(asked.last, '위 문장으로 발표 연습할게. 피드백해줘.');

    // Reopen -> × dismisses the pill for THIS ask only (design/516):
    // the saved default pin stays intact for the next question.
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('ai_ask_pinned_clear')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_pinned_pill')), findsNothing);
    expect(await store.loadPinnedId(), 'p2');
  });

  testWidgets('design/515 toolbar sheet shows AI ask without highlight controls',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => showAnnotationToolbarSheet(
            context: context,
            promptStore: MemoryAiAskPromptStore(),
            sentencePlain: 'Ants are small.',
          ),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('AI로 묻기'), findsOneWidget);
    expect(find.text('Ants are small.'), findsOneWidget);
    expect(find.text('하이라이트'), findsNothing);
    expect(find.text('메모 저장'), findsNothing);
  });

  test('design/515 prompt sync pulls newer remote list+pin and pushes local edits', () async {
    AiPromptsRemote remote = const AiPromptsRemote(
      hasData: true,
      prompts: [
        AiAskPrompt(id: 'p_pc', body: 'PC에서 만든 발표 프롬프트', createdAt: '2026-12-01T00:00:00Z'),
      ],
      pinnedId: 'p_pc',
      updatedAt: '2026-12-01T05:00:00Z',
    );
    var pushes = 0;
    AiAskPromptSync.instance.bindForTest(
      uid: 'u_515',
      fetch: () async => remote,
      push: ({required prompts, required pinnedId, required updatedAt}) async {
        pushes++;
        remote = AiPromptsRemote(
          hasData: true,
          prompts: prompts,
          pinnedId: pinnedId,
          updatedAt: updatedAt,
        );
        return remote;
      },
    );
    addTearDown(AiAskPromptSync.instance.clearSession);

    // Fresh phone seeds locally (no updatedAt), then pulls remote PC prompt + pin.
    final phone = MemoryAiAskPromptStore(syncWhenBound: true);
    await loadAiAskPromptsEnsuringSeed(phone);
    final changed = await AiAskPromptSync.instance.pullFromServer(store: phone);
    expect(changed, isTrue);
    expect((await phone.load()).map((e) => e.id).toList(), ['p_pc']);
    expect(await phone.loadPinnedId(), 'p_pc');

    // Unpinning on phone pushes pinnedId=null to server.
    await phone.setPinnedId(null);
    await Future<void>.delayed(Duration.zero);
    expect(pushes, greaterThanOrEqualTo(1));
    expect(remote.pinnedId, isNull);
  });

  testWidgets('design/515 pinned prompt is not duplicated in the list below the input',
      (tester) async {
    final store = MemoryAiAskPromptStore(
      seeded: true,
      pinnedId: 'p1',
      initial: const [
        AiAskPrompt(id: 'p1', body: '발표 연습 피드백해줘.', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p2', body: '단어 설명해줘.', createdAt: '2026-12-01'),
      ],
    );
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => showAnnotationToolbarSheet(
            context: context,
            promptStore: store,
            sentencePlain: 'Ants are small.',
          ),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_pinned_pill')), findsOneWidget);
    expect(find.text('발표 연습 피드백해줘.'), findsOneWidget);
    expect(find.text('단어 설명해줘.'), findsOneWidget);
  });

  test('design/516 prompt ordering, cycle wrap, reorder, and same-sentence recall helpers', () {
    const p1 = AiAskPrompt(id: 'p1', body: '첫번째', createdAt: '2026-12-01');
    const p2 = AiAskPrompt(id: 'p2', body: '두번째', createdAt: '2026-12-01');
    const p3 = AiAskPrompt(id: 'p3', body: '세번째', createdAt: '2026-12-01');

    // Pinned prompt is always index 0.
    expect(
      orderAiAskPromptsForPin(const [p1, p2, p3], 'p2').map((e) => e.id).toList(),
      ['p2', 'p1', 'p3'],
    );

    // Wrap-around stepping.
    expect(stepPromptCycleIndex(current: 0, count: 3, delta: 1), 1);
    expect(stepPromptCycleIndex(current: 2, count: 3, delta: 1), 0);
    expect(stepPromptCycleIndex(current: 0, count: 3, delta: -1), 2);

    // Reordering non-pinned prompts keeps pinned locked at index 0.
    final reordered = reorderNonPinnedPrompts(
      const [p1, p2, p3],
      pinnedId: 'p2',
      oldIndex: 0, // p1
      newIndex: 2, // after p3
    );
    expect(reordered.map((e) => e.id).toList(), ['p2', 'p3', 'p1']);

    // Same-sentence in-memory recall resets when leaving the sentence.
    final mem = LastSentenceAiAskMemory.instance;
    mem.clear();
    mem.remember(
      paperId: 'paperA',
      sentenceIndex: 4,
      sentencePlain: 'Ants are small.',
      userQuestion: '내 발표 설명',
    );
    expect(
      mem.questionFor(
        paperId: 'paperA',
        sentenceIndex: 4,
        sentencePlain: 'Ants are small.',
      ),
      '내 발표 설명',
    );
    // Moving to sentence 5 clears it even if we navigate back to 4.
    mem.syncScope(paperId: 'paperA', sentenceIndex: 5);
    expect(
      mem.questionFor(
        paperId: 'paperA',
        sentenceIndex: 4,
        sentencePlain: 'Ants are small.',
      ),
      '',
    );
  });

  testWidgets('design/516 swipeable prompt pill cycles without changing pin, and reuses last explanation',
      (tester) async {
    final store = MemoryAiAskPromptStore(
      seeded: true,
      pinnedId: 'p2',
      initial: const [
        AiAskPrompt(id: 'p1', body: '단어 설명', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p2', body: '발표 멘트 피드백', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p3', body: '날카로운 Q&A 질문', createdAt: '2026-12-01'),
      ],
    );
    final asked = <String?>[];
    String lastUserQuestion = '';
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async {
            String? raw;
            final res = await showAiAskTypeDialog(
              context: context,
              sentencePlain: 'Ants are small.',
              promptStore: store,
              lastQuestion: lastUserQuestion,
              onUserQuestion: (q) => raw = q,
            );
            if (res != null && raw != null) {
              lastUserQuestion = raw!;
            }
            asked.add(res);
          },
          child: const Text('open'),
        ),
      ),
    ));

    // 1st open: starts on pinned prompt p2 (1/3).
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('1/3'), findsOneWidget);
    expect(find.text('발표 멘트 피드백'), findsOneWidget);

    await tester.enterText(find.byType(TextField), '개미는 작다는 뜻입니다.');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(asked.last, '발표 멘트 피드백\n\n개미는 작다는 뜻입니다.');
    expect(lastUserQuestion, '개미는 작다는 뜻입니다.');

    // 2nd open on same sentence: starts back on p2 (1/3) with last question pre-filled!
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('1/3'), findsOneWidget);
    expect(find.byKey(const ValueKey('ai_ask_reused_hint')), findsOneWidget);

    // Swipe left twice on the pill: p2 -> p1 (2/3) -> p3 (3/3).
    await tester.fling(
      find.byKey(const ValueKey('ai_ask_pinned_pill')),
      const Offset(-200, 0),
      800,
    );
    await tester.pumpAndSettle();
    expect(find.text('2/3'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('ai_ask_prompt_next')));
    await tester.pumpAndSettle();
    expect(find.text('3/3'), findsOneWidget);

    // Saved pin must still be p2!
    expect(await store.loadPinnedId(), 'p2');

    // Hit Send immediately -> sends p3 + reused explanation!
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(asked.last, '날카로운 Q&A 질문\n\n개미는 작다는 뜻입니다.');

    // 3rd open: still starts at pinned p2; clear input button empties pre-filled text.
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('1/3'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('ai_ask_input_clear')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('ai_ask_reused_hint')), findsNothing);
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(asked.last, '발표 멘트 피드백');
  });

  testWidgets('design/516 prompt manage locks pinned prompt at top and exposes drag handles for others',
      (tester) async {
    final store = MemoryAiAskPromptStore(
      seeded: true,
      pinnedId: 'p2',
      initial: const [
        AiAskPrompt(id: 'p1', body: '단어 설명', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p2', body: '발표 멘트 피드백', createdAt: '2026-12-01'),
        AiAskPrompt(id: 'p3', body: '날카로운 Q&A 질문', createdAt: '2026-12-01'),
      ],
    );
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => showAiAskTypeDialog(
            context: context,
            sentencePlain: 'Ants are small.',
            promptStore: store,
          ),
          child: const Text('open'),
        ),
      ),
    ));

    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('관리'));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('prompt_manage_pinned_slot')), findsOneWidget);
    expect(find.byKey(const ValueKey('prompt_drag_p2')), findsNothing);
    expect(find.byKey(const ValueKey('prompt_drag_p1')), findsOneWidget);
    expect(find.byKey(const ValueKey('prompt_drag_p3')), findsOneWidget);
  });
}
