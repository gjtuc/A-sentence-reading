import 'dart:async';

import 'package:flutter/foundation.dart' show ValueListenable, kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/ai_ask_prompt_models.dart';
import '../api/ai_ask_prompt_store.dart';
import '../api/annotation_models.dart';
import 'voice_ask_overlay.dart';

/// Bottom sheet: AI ask on top (design/471), then paint colors + memo
/// (design/166 · 182).
Future<AnnotationToolbarResult?> showAnnotationToolbarSheet({
  required BuildContext context,
  List<AnnotationEvent> existing = const [],
  bool canAnnotate = true,
  AiAskPromptStore? promptStore,
  String sentencePlain = '',
  VoiceAskSource? voice,
}) {
  return showModalBottomSheet<AnnotationToolbarResult>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (ctx) {
      return _AnnotationToolbarBody(
        existing: existing,
        canAnnotate: canAnnotate,
        promptStore: promptStore ?? PrefsAiAskPromptStore(),
        sentencePlain: sentencePlain,
        voice: voice,
      );
    },
  );
}

enum AnnotationSheetAction {
  armPaint,
  saveMeta,
  deleteAll,
  askAi,
}

class AnnotationToolbarResult {
  const AnnotationToolbarResult({
    required this.action,
    this.color = 'yellow',
    this.note = '',
    this.existingId,
    this.promptBody,
  });

  final AnnotationSheetAction action;
  final String color;
  final String note;
  final String? existingId;
  final String? promptBody;

  /// Back-compat for callers that only checked [delete].
  bool get delete => action == AnnotationSheetAction.deleteAll;
}

class _AnnotationToolbarBody extends StatefulWidget {
  const _AnnotationToolbarBody({
    this.existing = const [],
    required this.canAnnotate,
    required this.promptStore,
    this.sentencePlain = '',
    this.voice,
  });

  final List<AnnotationEvent> existing;
  final bool canAnnotate;
  final AiAskPromptStore promptStore;
  final String sentencePlain;
  final VoiceAskSource? voice;

  @override
  State<_AnnotationToolbarBody> createState() => _AnnotationToolbarBodyState();
}

class _AnnotationToolbarBodyState extends State<_AnnotationToolbarBody> {
  late String _color;
  late final TextEditingController _noteCtrl;
  String? _existingId;
  List<AiAskPrompt> _prompts = const [];
  String? _pinnedId;
  final ValueNotifier<String?> _pinnedBody = ValueNotifier(null);
  bool _loadingPrompts = true;

  @override
  void initState() {
    super.initState();
    final first = widget.existing.isNotEmpty ? widget.existing.first : null;
    _color = first?.color ?? 'yellow';
    _existingId = first?.id;
    _noteCtrl = TextEditingController(text: first?.note ?? '');
    _loadPrompts();
  }

  void _syncPinned() {
    _pinnedBody.value = findPinnedAiAskPrompt(_prompts, _pinnedId)?.body;
  }

  Future<void> _loadPrompts() async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.promptStore);
    final pinnedId = await widget.promptStore.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _prompts = list;
      _pinnedId = pinnedId;
      _loadingPrompts = false;
    });
    _syncPinned();
  }

  Future<void> _clearPinned() async {
    setState(() => _pinnedId = null);
    _pinnedBody.value = null;
    await widget.promptStore.setPinnedId(null);
  }

  @override
  void dispose() {
    _noteCtrl.dispose();
    _pinnedBody.dispose();
    super.dispose();
  }

  void _needLogin() {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('주석을 쓰려면 로그인해 주세요.')),
    );
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.promptStore,
      initial: _prompts,
      initialPinnedId: _pinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() => _prompts = next);
        _syncPinned();
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() => _pinnedId = nextPinned);
        _syncPinned();
      },
    );
    await _loadPrompts();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: EdgeInsets.fromLTRB(
        16,
        8,
        16,
        16 + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Text('AI로 묻기', style: theme.textTheme.titleSmall),
                const Spacer(),
                TextButton(
                  onPressed: _managePrompts,
                  child: const Text('관리'),
                ),
              ],
            ),
            if (widget.sentencePlain.trim().isNotEmpty) ...[
              _AiAskSentenceQuote(sentence: widget.sentencePlain),
              const SizedBox(height: 8),
            ],
            AiAskQuestionField(
              voice: widget.voice,
              pinnedPrompt: _pinnedBody,
              onClearPinned: () => unawaited(_clearPinned()),
              onAsk: (q) => Navigator.pop(
                context,
                AnnotationToolbarResult(
                  action: AnnotationSheetAction.askAi,
                  promptBody: q,
                ),
              ),
            ),
            const SizedBox(height: 4),
            if (_loadingPrompts)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
              )
            else if (_prompts.isEmpty)
              Text(
                '저장된 프롬프트가 없습니다. 관리에서 추가하세요.',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              )
            else
              for (final p in _prompts)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: p.id == _pinnedId
                      ? Icon(
                          Icons.push_pin,
                          size: 18,
                          color: theme.colorScheme.primary,
                        )
                      : null,
                  title: Text(
                    p.body,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  trailing: const Icon(Icons.open_in_new, size: 18),
                  onTap: () {
                    HapticFeedback.selectionClick();
                    Navigator.pop(
                      context,
                      AnnotationToolbarResult(
                        action: AnnotationSheetAction.askAi,
                        promptBody: p.body,
                      ),
                    );
                  },
                ),
            const SizedBox(height: 8),
            const Divider(),
            Text('하이라이트', style: theme.textTheme.titleSmall),
            const SizedBox(height: 4),
            Text(
              widget.canAnnotate
                  ? '색을 고른 뒤 단어를 문지르세요 (꾹 누를 필요 없음)'
                  : '하이라이트는 로그인 후 사용할 수 있습니다',
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: [
                for (final c in annotationColors)
                  GestureDetector(
                    onTap: () {
                      if (!widget.canAnnotate) {
                        _needLogin();
                        return;
                      }
                      HapticFeedback.selectionClick();
                      Navigator.pop(
                        context,
                        AnnotationToolbarResult(
                          action: AnnotationSheetAction.armPaint,
                          color: c,
                        ),
                      );
                    },
                    child: Opacity(
                      opacity: widget.canAnnotate ? 1 : 0.4,
                      child: Container(
                        width: 40,
                        height: 40,
                        decoration: BoxDecoration(
                          color: annotationColorValue(c),
                          shape: BoxShape.circle,
                          border: Border.all(
                            color: theme.colorScheme.outlineVariant,
                          ),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
            if (widget.existing.isNotEmpty) ...[
              const SizedBox(height: 12),
              TextField(
                controller: _noteCtrl,
                enabled: widget.canAnnotate,
                decoration: const InputDecoration(
                  labelText: '메모 (선택) — 첫 번째 주석',
                  border: OutlineInputBorder(),
                ),
                maxLines: 3,
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  TextButton(
                    onPressed: !widget.canAnnotate
                        ? _needLogin
                        : () {
                            Navigator.pop(
                              context,
                              AnnotationToolbarResult(
                                action: AnnotationSheetAction.deleteAll,
                                color: _color,
                                existingId: _existingId,
                              ),
                            );
                          },
                    child: const Text('이 문장 주석 전부 삭제'),
                  ),
                  const Spacer(),
                  FilledButton(
                    onPressed: !widget.canAnnotate
                        ? _needLogin
                        : () {
                            HapticFeedback.mediumImpact();
                            Navigator.pop(
                              context,
                              AnnotationToolbarResult(
                                action: AnnotationSheetAction.saveMeta,
                                color: _color,
                                note: _noteCtrl.text.trim(),
                                existingId: _existingId,
                              ),
                            );
                          },
                    child: const Text('메모 저장'),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// design/514 — one-line quote bar above the AI ask box; tapping expands long sentences.
class _AiAskSentenceQuote extends StatefulWidget {
  const _AiAskSentenceQuote({required this.sentence});

  final String sentence;

  @override
  State<_AiAskSentenceQuote> createState() => _AiAskSentenceQuoteState();
}

class _AiAskSentenceQuoteState extends State<_AiAskSentenceQuote> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final flat = widget.sentence.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (flat.isEmpty) return const SizedBox.shrink();
    final preview = aiAskSentencePreview(flat);
    final canExpand = preview != flat;
    final theme = Theme.of(context);
    final child = Container(
      key: const ValueKey('ai_ask_sentence_quote'),
      padding: const EdgeInsets.only(left: 10, top: 2, bottom: 2),
      decoration: BoxDecoration(
        border: Border(
          left: BorderSide(
            width: 2.5,
            color: theme.colorScheme.outlineVariant,
          ),
        ),
      ),
      child: Text(
        _expanded ? flat : preview,
        maxLines: _expanded ? 4 : 1,
        overflow: TextOverflow.ellipsis,
        style: theme.textTheme.bodySmall?.copyWith(
          color: theme.colorScheme.onSurfaceVariant,
          height: 1.35,
        ),
      ),
    );
    if (!canExpand) return child;
    return InkWell(
      borderRadius: BorderRadius.circular(4),
      onTap: () => setState(() => _expanded = !_expanded),
      child: child,
    );
  }
}

/// design/419 — a question typed now, sent with the sentence on Enter.
class AiAskQuestionField extends StatefulWidget {
  const AiAskQuestionField({
    super.key,
    required this.onAsk,
    this.initial = '',
    this.autofocus = false,
    this.compact = kIsWeb,
    this.voice,
    this.listenFirst = false,
    this.pinnedPrompt,
    this.onClearPinned,
  });

  final ValueChanged<String> onAsk;
  final String initial;
  final bool autofocus;

  /// design/499 — Space on the web reader opens the box already listening.
  final bool listenFirst;
  /// design/472 — the web keeps the thin box; a long question wraps to two lines.
  final bool compact;

  /// design/475 — null hides the microphone.
  final VoiceAskSource? voice;

  /// design/514 — active pinned prompt docked above the input box.
  final ValueListenable<String?>? pinnedPrompt;
  final VoidCallback? onClearPinned;

  @override
  State<AiAskQuestionField> createState() => _AiAskQuestionFieldState();
}

class _AiAskQuestionFieldState extends State<AiAskQuestionField> {
  late final TextEditingController _ctrl =
      TextEditingController(text: widget.initial);
  final FocusNode _focus = FocusNode();

  @override
  void initState() {
    super.initState();
    _focus.addListener(_onFocusChange);
    if (widget.listenFirst && widget.voice != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_speak());
      });
    }
  }

  void _onFocusChange() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    _focus.removeListener(_onFocusChange);
    _ctrl.dispose();
    _focus.dispose();
    super.dispose();
  }

  String _currentPinned() => (widget.pinnedPrompt?.value ?? '').trim();

  void _send() {
    final combined = combineAiAskPrompt(
      pinnedPrompt: _currentPinned(),
      question: _ctrl.text,
    );
    if (combined.isEmpty) return;
    // design/498 — a spoken question goes as it is: the AI kept answering a
    // "this may be misheard" line, and the words come out right anyway.
    widget.onAsk(combined);
  }

  Future<void> _speak() async {
    final voice = widget.voice;
    if (voice == null) return;
    final source = widget.pinnedPrompt != null && voice.pinnedPrompt == null
        ? voice.withPinnedPrompt(widget.pinnedPrompt)
        : voice;
    final text = await showVoiceAskOverlay(context, source: source);
    if (!mounted || text == null || text.trim().isEmpty) return;
    final had = _ctrl.text.trim();
    final next = had.isEmpty ? text.trim() : '$had ${text.trim()}';
    _ctrl.value = TextEditingValue(
      text: next,
      selection: TextSelection.collapsed(offset: next.length),
    );
    _focus.requestFocus();
  }

  Widget _buildField(BuildContext context, {required String pinned}) {
    // design/471 — several lines tall and wrapping, but still one line of text:
    // Enter and the keyboard's send key send it, so there is no line break.
    // design/498 — big enough to hit without looking.
    final theme = Theme.of(context);
    final iconSize = widget.compact ? 30.0 : 34.0;
    final send = IconButton(
      tooltip: 'Google AI에 묻기',
      iconSize: iconSize,
      color: theme.colorScheme.primary,
      icon: const Icon(Icons.send),
      onPressed: _send,
    );
    final suffix = widget.voice == null
        ? send
        : Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              IconButton(
                key: const ValueKey('ai_ask_mic'),
                tooltip: '말로 묻기',
                iconSize: iconSize,
                icon: const Icon(Icons.mic_none),
                onPressed: () => unawaited(_speak()),
              ),
              send,
            ],
          );
    if (pinned.isEmpty) {
      return TextField(
        controller: _ctrl,
        focusNode: _focus,
        autofocus: widget.autofocus,
        keyboardType: TextInputType.text,
        textInputAction: TextInputAction.send,
        minLines: widget.compact ? 1 : 3,
        maxLines: widget.compact ? 2 : 5,
        style: widget.compact ? null : const TextStyle(fontSize: 16),
        onSubmitted: (_) => _send(),
        decoration: InputDecoration(
          hintText: '질문을 입력하고 Enter',
          border: const OutlineInputBorder(),
          isDense: widget.compact,
          suffixIcon: suffix,
        ),
      );
    }
    // design/514 — unified rounded box with the pinned prompt pill docked above the input.
    final borderColor = _focus.hasFocus
        ? theme.colorScheme.primary
        : theme.colorScheme.outline;
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: borderColor,
          width: _focus.hasFocus ? 1.8 : 1.0,
        ),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(10, 10, 10, 2),
            child: Container(
              key: const ValueKey('ai_ask_pinned_pill'),
              padding: const EdgeInsets.fromLTRB(10, 7, 6, 7),
              decoration: BoxDecoration(
                color: theme.colorScheme.surfaceContainerHighest,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Icon(
                      Icons.subdirectory_arrow_right,
                      size: 16,
                      color: theme.colorScheme.primary,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      pinned,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurface,
                        height: 1.35,
                      ),
                    ),
                  ),
                  if (widget.onClearPinned != null)
                    Tooltip(
                      message: '프롬프트 고정 해제',
                      child: InkWell(
                        key: const ValueKey('ai_ask_pinned_clear'),
                        borderRadius: BorderRadius.circular(12),
                        onTap: widget.onClearPinned,
                        child: Padding(
                          padding: const EdgeInsets.all(2),
                          child: Icon(
                            Icons.close,
                            size: 16,
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
          TextField(
            controller: _ctrl,
            focusNode: _focus,
            autofocus: widget.autofocus,
            keyboardType: TextInputType.text,
            textInputAction: TextInputAction.send,
            minLines: widget.compact ? 1 : 3,
            maxLines: widget.compact ? 2 : 5,
            style: widget.compact ? null : const TextStyle(fontSize: 16),
            onSubmitted: (_) => _send(),
            decoration: InputDecoration(
              hintText: '이어서 말하거나 입력 (비우고 Enter면 프롬프트만 전송)',
              border: InputBorder.none,
              contentPadding: EdgeInsets.fromLTRB(
                12,
                widget.compact ? 8 : 10,
                4,
                widget.compact ? 8 : 10,
              ),
              isDense: widget.compact,
              suffixIcon: suffix,
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final listenable = widget.pinnedPrompt;
    if (listenable == null) {
      return _buildField(context, pinned: '');
    }
    return ValueListenableBuilder<String?>(
      valueListenable: listenable,
      builder: (context, raw, _) =>
          _buildField(context, pinned: (raw ?? '').trim()),
    );
  }
}

/// design/419 — a typed letter or Enter opens the question box; shortcuts with
/// Ctrl, Alt or Cmd, the arrows and Space do not. The letter itself is dropped:
/// with no text field focused the browser types Latin letters even in Korean
/// mode, so keeping it would start a Korean question with a stray letter.
bool aiAskOpensOnKey(
  KeyEvent event, {
  required bool ctrl,
  required bool alt,
  required bool meta,
}) {
  if (event is! KeyDownEvent || ctrl || alt || meta) return false;
  final key = event.logicalKey;
  if (key == LogicalKeyboardKey.enter || key == LogicalKeyboardKey.numpadEnter) {
    return true;
  }
  final ch = event.character;
  if (ch == null || ch.trim().isEmpty) return false;
  return ch.runes.every((r) => r >= 0x21 && r != 0x7f);
}

/// design/499 — a bare Space asks by voice. The listening screen already ends
/// the question on Space, so the whole ask stays on the keyboard.
bool aiAskSpeaksOnKey(
  KeyEvent event, {
  required bool ctrl,
  required bool alt,
  required bool meta,
}) {
  if (event is! KeyDownEvent || ctrl || alt || meta) return false;
  return event.logicalKey == LogicalKeyboardKey.space;
}

/// design/419 — the web reader's keyboard: a key opens this, the question is
/// typed, Enter sends it with the sentence. Saved prompts sit below as chips.
Future<String?> showAiAskTypeDialog({
  required BuildContext context,
  required String sentencePlain,
  AiAskPromptStore? promptStore,
  VoiceAskSource? voice,
  bool listenFirst = false,
}) {
  return showDialog<String>(
    context: context,
    builder: (ctx) => _AiAskTypeDialog(
      sentencePlain: sentencePlain,
      store: promptStore ?? PrefsAiAskPromptStore(),
      voice: voice,
      listenFirst: listenFirst,
    ),
  );
}

class _AiAskTypeDialog extends StatefulWidget {
  const _AiAskTypeDialog({
    required this.sentencePlain,
    required this.store,
    this.voice,
    this.listenFirst = false,
  });

  final String sentencePlain;
  final AiAskPromptStore store;
  final VoiceAskSource? voice;
  final bool listenFirst;

  @override
  State<_AiAskTypeDialog> createState() => _AiAskTypeDialogState();
}

class _AiAskTypeDialogState extends State<_AiAskTypeDialog> {
  List<AiAskPrompt> _prompts = const [];
  String? _pinnedId;
  final ValueNotifier<String?> _pinnedBody = ValueNotifier(null);

  @override
  void initState() {
    super.initState();
    unawaited(_loadPrompts());
  }

  @override
  void dispose() {
    _pinnedBody.dispose();
    super.dispose();
  }

  void _syncPinned() {
    _pinnedBody.value = findPinnedAiAskPrompt(_prompts, _pinnedId)?.body;
  }

  Future<void> _loadPrompts() async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.store);
    final pinnedId = await widget.store.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _prompts = list;
      _pinnedId = pinnedId;
    });
    _syncPinned();
  }

  Future<void> _clearPinned() async {
    setState(() => _pinnedId = null);
    _pinnedBody.value = null;
    await widget.store.setPinnedId(null);
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.store,
      initial: _prompts,
      initialPinnedId: _pinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() => _prompts = next);
        _syncPinned();
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() => _pinnedId = nextPinned);
        _syncPinned();
      },
    );
    await _loadPrompts();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AlertDialog(
      title: Row(
        children: [
          const Expanded(child: Text('이 문장을 AI에게 묻기')),
          TextButton(
            onPressed: _managePrompts,
            child: const Text('관리'),
          ),
        ],
      ),
      content: SizedBox(
        width: 560,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _AiAskSentenceQuote(sentence: widget.sentencePlain),
            const SizedBox(height: 12),
            AiAskQuestionField(
              autofocus: true,
              voice: widget.voice,
              listenFirst: widget.listenFirst,
              pinnedPrompt: _pinnedBody,
              onClearPinned: () => unawaited(_clearPinned()),
              onAsk: (q) => Navigator.pop(context, q),
            ),
            if (_prompts.isNotEmpty) ...[
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final p in _prompts)
                    ActionChip(
                      avatar: p.id == _pinnedId
                          ? Icon(
                              Icons.push_pin,
                              size: 16,
                              color: theme.colorScheme.primary,
                            )
                          : null,
                      label: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 480),
                        child: Text(p.body, overflow: TextOverflow.ellipsis),
                      ),
                      onPressed: () => Navigator.pop(context, p.body),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('닫기'),
        ),
      ],
    );
  }
}

/// design/434 — what the figure dialog asks for. An empty [question] copies the
/// figure alone; the question is then typed on the AI page.
class FigureAiAsk {
  const FigureAiAsk(this.question);

  final String question;
}

/// design/434 — the figure window's question box. The AI page keeps only the
/// picture when a picture and text are pasted together, so the question goes
/// to the clipboard first and the picture after it: Ctrl+V pastes the picture
/// and Win+V's list still holds the question.
Future<FigureAiAsk?> showFigureAiAskDialog({
  required BuildContext context,
  required Uint8List image,
  AiAskPromptStore? promptStore,
}) {
  return showDialog<FigureAiAsk>(
    context: context,
    builder: (ctx) => _FigureAiAskDialog(
      image: image,
      store: promptStore ?? PrefsAiAskPromptStore(),
    ),
  );
}

const kFigureAiAskSteps = [
  '질문을 적거나 아래 질문을 고르면, 그림과 질문이 복사되고 AI 창이 열려요.',
  'AI 창 입력칸을 누르고 Ctrl+V 를 누르면 그림이 들어가요.',
  '이어서 Win+V 를 누르고, 목록에서 질문 글을 눌러 넣은 뒤 Enter 를 눌러요. '
      '(Win+V 가 처음이면 "켜기"를 한 번 눌러 주세요.)',
];

class _FigureAiAskDialog extends StatefulWidget {
  const _FigureAiAskDialog({required this.image, required this.store});

  final Uint8List image;
  final AiAskPromptStore store;

  @override
  State<_FigureAiAskDialog> createState() => _FigureAiAskDialogState();
}

class _FigureAiAskDialogState extends State<_FigureAiAskDialog> {
  List<AiAskPrompt> _prompts = const [];
  String? _pinnedId;
  final ValueNotifier<String?> _pinnedBody = ValueNotifier(null);

  @override
  void initState() {
    super.initState();
    unawaited(_loadPrompts());
  }

  @override
  void dispose() {
    _pinnedBody.dispose();
    super.dispose();
  }

  void _syncPinned() {
    _pinnedBody.value = findPinnedAiAskPrompt(_prompts, _pinnedId)?.body;
  }

  Future<void> _loadPrompts() async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.store);
    final pinnedId = await widget.store.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _prompts = list;
      _pinnedId = pinnedId;
    });
    _syncPinned();
  }

  Future<void> _clearPinned() async {
    setState(() => _pinnedId = null);
    _pinnedBody.value = null;
    await widget.store.setPinnedId(null);
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.store,
      initial: _prompts,
      initialPinnedId: _pinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() => _prompts = next);
        _syncPinned();
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() => _pinnedId = nextPinned);
        _syncPinned();
      },
    );
    await _loadPrompts();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final steps = theme.textTheme.bodyMedium?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
    );
    return AlertDialog(
      title: Row(
        children: [
          const Expanded(child: Text('이 그림을 AI에게 묻기')),
          TextButton(
            onPressed: _managePrompts,
            child: const Text('관리'),
          ),
        ],
      ),
      content: SizedBox(
        width: 560,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 220),
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(6),
                  child: Image.memory(widget.image, fit: BoxFit.contain),
                ),
              ),
              const SizedBox(height: 12),
              Text('쓰는 법', style: theme.textTheme.titleSmall),
              const SizedBox(height: 4),
              for (var i = 0; i < kFigureAiAskSteps.length; i++)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Text('${i + 1}. ${kFigureAiAskSteps[i]}', style: steps),
                ),
              const SizedBox(height: 12),
              AiAskQuestionField(
                autofocus: true,
                pinnedPrompt: _pinnedBody,
                onClearPinned: () => unawaited(_clearPinned()),
                onAsk: (q) => Navigator.pop(context, FigureAiAsk(q)),
              ),
              if (_prompts.isNotEmpty) ...[
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final p in _prompts)
                      ActionChip(
                        avatar: p.id == _pinnedId
                            ? Icon(
                                Icons.push_pin,
                                size: 16,
                                color: theme.colorScheme.primary,
                              )
                            : null,
                        label: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 480),
                          child: Text(p.body, overflow: TextOverflow.ellipsis),
                        ),
                        onPressed: () => Navigator.pop(context, FigureAiAsk(p.body)),
                      ),
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context, const FigureAiAsk('')),
          child: const Text('그림만 복사하고 AI 열기'),
        ),
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('닫기'),
        ),
      ],
    );
  }
}

Future<void> _showPromptManage(
  BuildContext context, {
  required AiAskPromptStore store,
  required List<AiAskPrompt> initial,
  required String? initialPinnedId,
  required ValueChanged<List<AiAskPrompt>> onChanged,
  required ValueChanged<String?> onPinnedChanged,
}) {
  Widget sheet() => _PromptManageSheet(
        store: store,
        initial: initial,
        initialPinnedId: initialPinnedId,
        onChanged: onChanged,
        onPinnedChanged: onPinnedChanged,
      );
  if (kIsWeb) {
    return showDialog<void>(
      context: context,
      builder: (ctx) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520),
          child: sheet(),
        ),
      ),
    );
  }
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (ctx) => sheet(),
  );
}

class _PromptManageSheet extends StatefulWidget {
  const _PromptManageSheet({
    required this.store,
    required this.initial,
    required this.onChanged,
    this.initialPinnedId,
    this.onPinnedChanged,
  });

  final AiAskPromptStore store;
  final List<AiAskPrompt> initial;
  final ValueChanged<List<AiAskPrompt>> onChanged;
  final String? initialPinnedId;
  final ValueChanged<String?>? onPinnedChanged;

  @override
  State<_PromptManageSheet> createState() => _PromptManageSheetState();
}

class _PromptManageSheetState extends State<_PromptManageSheet> {
  late List<AiAskPrompt> _list;
  String? _pinnedId;
  final _ctrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _list = List.of(widget.initial);
    _pinnedId = widget.initialPinnedId;
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  Future<void> _persist() async {
    await widget.store.save(_list);
    // Seed flag stays true even if empty (182 J8).
    await widget.store.setSeeded(true);
    widget.onChanged(List.of(_list));
  }

  Future<void> _togglePin(AiAskPrompt p) async {
    final next = _pinnedId == p.id ? null : p.id;
    setState(() => _pinnedId = next);
    await widget.store.setPinnedId(next);
    widget.onPinnedChanged?.call(next);
  }

  Future<void> _add() async {
    final body = _ctrl.text.trim();
    if (body.isEmpty) return;
    setState(() {
      _list = [
        ..._list,
        AiAskPrompt(
          id: newAiAskPromptId(),
          body: body,
          createdAt: DateTime.now().toUtc().toIso8601String(),
        ),
      ];
      _ctrl.clear();
    });
    await _persist();
  }

  Future<void> _edit(AiAskPrompt p) async {
    final ctrl = TextEditingController(text: p.body);
    final next = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('프롬프트 수정'),
        content: TextField(
          controller: ctrl,
          maxLines: 4,
          decoration: const InputDecoration(border: OutlineInputBorder()),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('취소')),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('저장'),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (next == null || next.isEmpty) return;
    setState(() {
      _list = _list
          .map((e) => e.id == p.id ? e.copyWith(body: next) : e)
          .toList();
    });
    await _persist();
  }

  Future<void> _delete(AiAskPrompt p) async {
    final wasPinned = _pinnedId == p.id;
    setState(() {
      _list = _list.where((e) => e.id != p.id).toList();
      if (wasPinned) _pinnedId = null;
    });
    if (wasPinned) {
      await widget.store.setPinnedId(null);
      widget.onPinnedChanged?.call(null);
    }
    await _persist();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: EdgeInsets.fromLTRB(
        16,
        8,
        16,
        16 + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text('프롬프트 관리', style: theme.textTheme.titleMedium),
                ),
                if (kIsWeb)
                  IconButton(
                    tooltip: '닫기',
                    icon: const Icon(Icons.close),
                    onPressed: () => Navigator.pop(context),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _ctrl,
              decoration: const InputDecoration(
                labelText: '새 프롬프트',
                border: OutlineInputBorder(),
              ),
              maxLines: 2,
            ),
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton(onPressed: _add, child: const Text('추가')),
            ),
            const Divider(),
            for (final p in _list)
              ListTile(
                contentPadding: const EdgeInsets.only(left: 4),
                title: Text(p.body, maxLines: 3, overflow: TextOverflow.ellipsis),
                subtitle: p.id == _pinnedId
                    ? Text(
                        '핀 고정됨 · 질문 위에 자동으로 붙어요',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: theme.colorScheme.primary,
                        ),
                      )
                    : null,
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      key: ValueKey('prompt_pin_${p.id}'),
                      tooltip: p.id == _pinnedId ? '프롬프트 고정 해제' : '프롬프트로 고정',
                      icon: Icon(
                        p.id == _pinnedId
                            ? Icons.push_pin
                            : Icons.push_pin_outlined,
                        color: p.id == _pinnedId
                            ? theme.colorScheme.primary
                            : null,
                      ),
                      onPressed: () => _togglePin(p),
                    ),
                    IconButton(
                      tooltip: '수정',
                      icon: const Icon(Icons.edit_outlined),
                      onPressed: () => _edit(p),
                    ),
                    IconButton(
                      tooltip: '삭제',
                      icon: const Icon(Icons.delete_outline),
                      onPressed: () => _delete(p),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}
