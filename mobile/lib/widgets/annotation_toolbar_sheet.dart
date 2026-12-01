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
  String lastQuestion = '',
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
        lastQuestion: lastQuestion,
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
    this.userQuestion,
  });

  final AnnotationSheetAction action;
  final String color;
  final String note;
  final String? existingId;
  final String? promptBody;
  final String? userQuestion;

  /// Back-compat for callers that only checked [delete].
  bool get delete => action == AnnotationSheetAction.deleteAll;
}

/// design/516 — ephemeral active prompt selection for a single AI-ask open:
/// starts on the saved pinned prompt, swipes across [pinned, ...others],
/// and dismisses with × for this ask only without clearing the saved pin.
class _PromptCycleController {
  List<AiAskPrompt> ordered = const [];
  String? savedPinnedId;
  String? activeId;
  bool dismissed = false;
  final ValueNotifier<String?> activeBody = ValueNotifier(null);

  void dispose() => activeBody.dispose();

  void applyLoaded(
    List<AiAskPrompt> prompts,
    String? pinnedId, {
    bool resetToPin = false,
  }) {
    savedPinnedId = pinnedId;
    ordered = orderAiAskPromptsForPin(prompts, pinnedId);
    if (resetToPin) {
      dismissed = false;
      activeId = findPinnedAiAskPrompt(ordered, pinnedId)?.id;
    } else if (dismissed) {
      activeId = null;
    } else {
      final keepActive =
          activeId != null && ordered.any((p) => p.id == activeId);
      if (!keepActive) {
        activeId = findPinnedAiAskPrompt(ordered, pinnedId)?.id;
      }
    }
    _syncBody();
  }

  void dismissForThisAsk() {
    dismissed = true;
    activeId = null;
    _syncBody();
  }

  void step(int delta) {
    if (ordered.length < 2 || activeId == null) return;
    final idx = ordered.indexWhere((p) => p.id == activeId);
    if (idx < 0) return;
    final nextIdx = stepPromptCycleIndex(
      current: idx,
      count: ordered.length,
      delta: delta,
    );
    activeId = ordered[nextIdx].id;
    _syncBody();
  }

  bool get canStep => ordered.length >= 2 && activeId != null;

  String? get positionLabel {
    if (!canStep) return null;
    final idx = ordered.indexWhere((p) => p.id == activeId);
    if (idx < 0) return null;
    return '${idx + 1}/${ordered.length}';
  }

  List<AiAskPrompt> get otherPrompts => [
        for (final p in ordered)
          if (p.id != activeId) p,
      ];

  void _syncBody() {
    activeBody.value = findPinnedAiAskPrompt(ordered, activeId)?.body;
  }
}

class _AnnotationToolbarBody extends StatefulWidget {
  const _AnnotationToolbarBody({
    this.existing = const [],
    required this.canAnnotate,
    required this.promptStore,
    this.sentencePlain = '',
    this.voice,
    this.lastQuestion = '',
  });

  final List<AnnotationEvent> existing;
  final bool canAnnotate;
  final AiAskPromptStore promptStore;
  final String sentencePlain;
  final VoiceAskSource? voice;
  final String lastQuestion;

  @override
  State<_AnnotationToolbarBody> createState() => _AnnotationToolbarBodyState();
}

class _AnnotationToolbarBodyState extends State<_AnnotationToolbarBody> {
  final _cycle = _PromptCycleController();
  late String _draft = widget.lastQuestion;
  bool _loadingPrompts = true;

  @override
  void initState() {
    super.initState();
    _loadPrompts(pullRemote: true, resetToPin: true);
  }

  Future<void> _loadPrompts({
    bool pullRemote = false,
    bool resetToPin = false,
  }) async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.promptStore);
    final pinnedId = await widget.promptStore.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _cycle.applyLoaded(list, pinnedId, resetToPin: resetToPin);
      _loadingPrompts = false;
    });
    if (pullRemote &&
        widget.promptStore is PrefsAiAskPromptStore &&
        AiAskPromptSync.instance.isBound) {
      unawaited(_refreshFromServer());
    }
  }

  Future<void> _refreshFromServer() async {
    final changed =
        await AiAskPromptSync.instance.pullFromServer(store: widget.promptStore);
    if (changed && mounted) {
      await _loadPrompts();
    }
  }

  void _dismissForThisAsk() {
    setState(() => _cycle.dismissForThisAsk());
  }

  void _stepPrompt(int delta) {
    HapticFeedback.selectionClick();
    setState(() => _cycle.step(delta));
  }

  @override
  void dispose() {
    _cycle.dispose();
    super.dispose();
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.promptStore,
      initial: _cycle.ordered,
      initialPinnedId: _cycle.savedPinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(next, _cycle.savedPinnedId, resetToPin: true);
        });
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(_cycle.ordered, nextPinned, resetToPin: true);
        });
      },
    );
    await _loadPrompts(resetToPin: true);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final others = _cycle.otherPrompts;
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
              initial: widget.lastQuestion,
              initialIsReused: widget.lastQuestion.trim().isNotEmpty,
              voice: widget.voice,
              pinnedPrompt: _cycle.activeBody,
              promptPositionLabel: _cycle.positionLabel,
              onStepPrompt: _cycle.canStep ? _stepPrompt : null,
              onClearPinned: _dismissForThisAsk,
              onDraftChanged: (text) => _draft = text,
              onAsk: (_) {},
              onAskDetail: (d) => Navigator.pop(
                context,
                AnnotationToolbarResult(
                  action: AnnotationSheetAction.askAi,
                  promptBody: d.combined,
                  userQuestion: d.rawQuestion,
                ),
              ),
            ),
            const SizedBox(height: 4),
            if (_loadingPrompts)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
              )
            else if (_cycle.ordered.isEmpty)
              Text(
                '저장된 프롬프트가 없습니다. 관리에서 추가하세요.',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              )
            else
              for (final p in others)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(
                    p.body,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  trailing: const Icon(Icons.open_in_new, size: 18),
                  onTap: () {
                    HapticFeedback.selectionClick();
                    final raw = _draft.trim();
                    final combined = combineAiAskPrompt(
                      pinnedPrompt: p.body,
                      question: raw,
                    );
                    Navigator.pop(
                      context,
                      AnnotationToolbarResult(
                        action: AnnotationSheetAction.askAi,
                        promptBody: combined,
                        userQuestion: raw,
                      ),
                    );
                  },
                ),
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
    this.onAskDetail,
    this.onDraftChanged,
    this.initial = '',
    this.initialIsReused = false,
    this.autofocus = false,
    this.compact = kIsWeb,
    this.voice,
    this.listenFirst = false,
    this.pinnedPrompt,
    this.promptPositionLabel,
    this.onStepPrompt,
    this.onClearPinned,
  });

  final ValueChanged<String> onAsk;
  final ValueChanged<({String combined, String rawQuestion})>? onAskDetail;
  final ValueChanged<String>? onDraftChanged;
  final String initial;

  /// design/516 — true when [initial] came from the user's previous question on
  /// this same sentence; speaking replaces it instead of appending.
  final bool initialIsReused;
  final bool autofocus;

  /// design/499 — Space on the web reader opens the box already listening.
  final bool listenFirst;
  /// design/472 — the web keeps the thin box; a long question wraps to two lines.
  final bool compact;

  /// design/475 — null hides the microphone.
  final VoiceAskSource? voice;

  /// design/514 · 516 — active prompt docked above the input box, swipeable
  /// across saved prompts when [onStepPrompt] is provided.
  final ValueListenable<String?>? pinnedPrompt;
  final String? promptPositionLabel;
  final ValueChanged<int>? onStepPrompt;
  final VoidCallback? onClearPinned;

  @override
  State<AiAskQuestionField> createState() => _AiAskQuestionFieldState();
}

class _AiAskQuestionFieldState extends State<AiAskQuestionField> {
  late final TextEditingController _ctrl =
      TextEditingController(text: widget.initial);
  final FocusNode _focus = FocusNode();
  late bool _reusedUntouched =
      widget.initialIsReused && widget.initial.trim().isNotEmpty;
  double _pillDragDx = 0;

  @override
  void initState() {
    super.initState();
    _focus.addListener(_onFocusChange);
    _ctrl.addListener(_onTextChange);
    if (widget.listenFirst && widget.voice != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_speak());
      });
    }
  }

  void _onFocusChange() {
    if (mounted) setState(() {});
  }

  void _onTextChange() {
    widget.onDraftChanged?.call(_ctrl.text);
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    _focus.removeListener(_onFocusChange);
    _ctrl.removeListener(_onTextChange);
    _ctrl.dispose();
    _focus.dispose();
    super.dispose();
  }

  String _currentPinned() => (widget.pinnedPrompt?.value ?? '').trim();

  void _clearInput() {
    if (_reusedUntouched) {
      setState(() => _reusedUntouched = false);
    }
    _ctrl.clear();
    _focus.requestFocus();
  }

  void _send() {
    final raw = _ctrl.text.trim();
    final combined = combineAiAskPrompt(
      pinnedPrompt: _currentPinned(),
      question: raw,
    );
    if (combined.isEmpty) return;
    // design/498 — a spoken question goes as it is: the AI kept answering a
    // "this may be misheard" line, and the words come out right anyway.
    widget.onAskDetail?.call((combined: combined, rawQuestion: raw));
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
    final clean = text.trim();
    final had = _reusedUntouched ? '' : _ctrl.text.trim();
    _reusedUntouched = false;
    final next = had.isEmpty ? clean : '$had $clean';
    _ctrl.value = TextEditingValue(
      text: next,
      selection: TextSelection.collapsed(offset: next.length),
    );
    _focus.requestFocus();
  }

  Widget _buildPill(BuildContext context, {required String pinned}) {
    final theme = Theme.of(context);
    final canStep = widget.onStepPrompt != null;
    final pill = Container(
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
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 140),
              child: Align(
                key: ValueKey(pinned),
                alignment: Alignment.centerLeft,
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
            ),
          ),
          if (canStep) ...[
            const SizedBox(width: 4),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Tooltip(
                  message: '이전 프롬프트',
                  child: InkWell(
                    key: const ValueKey('ai_ask_prompt_prev'),
                    borderRadius: BorderRadius.circular(12),
                    onTap: () => widget.onStepPrompt!(-1),
                    child: Padding(
                      padding: const EdgeInsets.all(2),
                      child: Icon(
                        Icons.chevron_left,
                        size: 16,
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                ),
                if (widget.promptPositionLabel != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 2),
                    child: Text(
                      widget.promptPositionLabel!,
                      key: const ValueKey('ai_ask_prompt_pos'),
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                Tooltip(
                  message: '다음 프롬프트',
                  child: InkWell(
                    key: const ValueKey('ai_ask_prompt_next'),
                    borderRadius: BorderRadius.circular(12),
                    onTap: () => widget.onStepPrompt!(1),
                    child: Padding(
                      padding: const EdgeInsets.all(2),
                      child: Icon(
                        Icons.chevron_right,
                        size: 16,
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ],
          if (widget.onClearPinned != null) ...[
            const SizedBox(width: 2),
            Tooltip(
              message: '이번 질문에서 프롬프트 빼기',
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
        ],
      ),
    );
    if (!canStep) return pill;
    return MouseRegion(
      cursor: SystemMouseCursors.grab,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onHorizontalDragStart: (_) => _pillDragDx = 0,
        onHorizontalDragUpdate: (d) => _pillDragDx += d.delta.dx,
        onHorizontalDragCancel: () => _pillDragDx = 0,
        onHorizontalDragEnd: (d) {
          final v = d.primaryVelocity ?? 0;
          if (v < -120 || _pillDragDx <= -36) {
            widget.onStepPrompt!(1);
          } else if (v > 120 || _pillDragDx >= 36) {
            widget.onStepPrompt!(-1);
          }
          _pillDragDx = 0;
        },
        child: pill,
      ),
    );
  }

  Widget _buildField(BuildContext context, {required String pinned}) {
    // design/471 — several lines tall and wrapping, but still one line of text:
    // Enter and the keyboard's send key send it, so there is no line break.
    // design/498 — big enough to hit without looking.
    final theme = Theme.of(context);
    final iconSize = widget.compact ? 30.0 : 34.0;
    final hasText = _ctrl.text.isNotEmpty;
    final send = IconButton(
      tooltip: 'Google AI에 묻기',
      iconSize: iconSize,
      color: theme.colorScheme.primary,
      icon: const Icon(Icons.send),
      onPressed: _send,
    );
    final suffix = Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (hasText)
          IconButton(
            key: const ValueKey('ai_ask_input_clear'),
            tooltip: '입력 지우기',
            iconSize: 18,
            color: theme.colorScheme.onSurfaceVariant,
            icon: const Icon(Icons.cancel_outlined),
            onPressed: _clearInput,
          ),
        if (widget.voice != null)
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
    final reusedCaption = _reusedUntouched
        ? Padding(
            key: const ValueKey('ai_ask_reused_hint'),
            padding: const EdgeInsets.fromLTRB(12, 6, 12, 0),
            child: Text(
              '방금 질문한 내용 · 프롬프트만 바꿔 바로 재질문',
              style: theme.textTheme.labelSmall?.copyWith(
                color: theme.colorScheme.primary,
              ),
            ),
          )
        : null;
    if (pinned.isEmpty) {
      return Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (reusedCaption != null) ...[
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: reusedCaption,
            ),
          ],
          TextField(
            controller: _ctrl,
            focusNode: _focus,
            autofocus: widget.autofocus,
            keyboardType: TextInputType.text,
            textInputAction: TextInputAction.send,
            minLines: widget.compact ? 1 : 3,
            maxLines: widget.compact ? 2 : 5,
            style: widget.compact ? null : const TextStyle(fontSize: 16),
            onChanged: (_) {
              if (_reusedUntouched) setState(() => _reusedUntouched = false);
            },
            onSubmitted: (_) => _send(),
            decoration: InputDecoration(
              hintText: '질문을 입력하고 Enter',
              border: const OutlineInputBorder(),
              isDense: widget.compact,
              suffixIcon: suffix,
            ),
          ),
        ],
      );
    }
    // design/514 · 516 — unified rounded box with the swipeable prompt pill
    // docked above the input.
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
            child: _buildPill(context, pinned: pinned),
          ),
          if (reusedCaption != null) reusedCaption,
          TextField(
            controller: _ctrl,
            focusNode: _focus,
            autofocus: widget.autofocus,
            keyboardType: TextInputType.text,
            textInputAction: TextInputAction.send,
            minLines: widget.compact ? 1 : 3,
            maxLines: widget.compact ? 2 : 5,
            style: widget.compact ? null : const TextStyle(fontSize: 16),
            onChanged: (_) {
              if (_reusedUntouched) setState(() => _reusedUntouched = false);
            },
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
  String lastQuestion = '',
  ValueChanged<String>? onUserQuestion,
}) {
  return showDialog<String>(
    context: context,
    builder: (ctx) => _AiAskTypeDialog(
      sentencePlain: sentencePlain,
      store: promptStore ?? PrefsAiAskPromptStore(),
      voice: voice,
      listenFirst: listenFirst,
      lastQuestion: lastQuestion,
      onUserQuestion: onUserQuestion,
    ),
  );
}

class _AiAskTypeDialog extends StatefulWidget {
  const _AiAskTypeDialog({
    required this.sentencePlain,
    required this.store,
    this.voice,
    this.listenFirst = false,
    this.lastQuestion = '',
    this.onUserQuestion,
  });

  final String sentencePlain;
  final AiAskPromptStore store;
  final VoiceAskSource? voice;
  final bool listenFirst;
  final String lastQuestion;
  final ValueChanged<String>? onUserQuestion;

  @override
  State<_AiAskTypeDialog> createState() => _AiAskTypeDialogState();
}

class _AiAskTypeDialogState extends State<_AiAskTypeDialog> {
  final _cycle = _PromptCycleController();
  late String _draft = widget.lastQuestion;

  @override
  void initState() {
    super.initState();
    unawaited(_loadPrompts(pullRemote: true, resetToPin: true));
  }

  @override
  void dispose() {
    _cycle.dispose();
    super.dispose();
  }

  Future<void> _loadPrompts({
    bool pullRemote = false,
    bool resetToPin = false,
  }) async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.store);
    final pinnedId = await widget.store.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _cycle.applyLoaded(list, pinnedId, resetToPin: resetToPin);
    });
    if (pullRemote &&
        widget.store is PrefsAiAskPromptStore &&
        AiAskPromptSync.instance.isBound) {
      unawaited(_refreshFromServer());
    }
  }

  Future<void> _refreshFromServer() async {
    final changed =
        await AiAskPromptSync.instance.pullFromServer(store: widget.store);
    if (changed && mounted) {
      await _loadPrompts();
    }
  }

  void _dismissForThisAsk() {
    setState(() => _cycle.dismissForThisAsk());
  }

  void _stepPrompt(int delta) {
    setState(() => _cycle.step(delta));
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.store,
      initial: _cycle.ordered,
      initialPinnedId: _cycle.savedPinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(next, _cycle.savedPinnedId, resetToPin: true);
        });
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(_cycle.ordered, nextPinned, resetToPin: true);
        });
      },
    );
    await _loadPrompts(resetToPin: true);
  }

  void _submit(String combined, String rawQuestion) {
    widget.onUserQuestion?.call(rawQuestion);
    Navigator.pop(context, combined);
  }

  @override
  Widget build(BuildContext context) {
    final others = _cycle.otherPrompts;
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
              initial: widget.lastQuestion,
              initialIsReused: widget.lastQuestion.trim().isNotEmpty,
              autofocus: true,
              voice: widget.voice,
              listenFirst: widget.listenFirst,
              pinnedPrompt: _cycle.activeBody,
              promptPositionLabel: _cycle.positionLabel,
              onStepPrompt: _cycle.canStep ? _stepPrompt : null,
              onClearPinned: _dismissForThisAsk,
              onDraftChanged: (text) => _draft = text,
              onAsk: (_) {},
              onAskDetail: (d) => _submit(d.combined, d.rawQuestion),
            ),
            if (others.isNotEmpty) ...[
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final p in others)
                    ActionChip(
                      label: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 480),
                        child: Text(p.body, overflow: TextOverflow.ellipsis),
                      ),
                      onPressed: () {
                        final raw = _draft.trim();
                        final combined = combineAiAskPrompt(
                          pinnedPrompt: p.body,
                          question: raw,
                        );
                        _submit(combined, raw);
                      },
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
  final _cycle = _PromptCycleController();
  String _draft = '';

  @override
  void initState() {
    super.initState();
    unawaited(_loadPrompts(pullRemote: true, resetToPin: true));
  }

  @override
  void dispose() {
    _cycle.dispose();
    super.dispose();
  }

  Future<void> _loadPrompts({
    bool pullRemote = false,
    bool resetToPin = false,
  }) async {
    final list = await loadAiAskPromptsEnsuringSeed(widget.store);
    final pinnedId = await widget.store.loadPinnedId();
    if (!mounted) return;
    setState(() {
      _cycle.applyLoaded(list, pinnedId, resetToPin: resetToPin);
    });
    if (pullRemote &&
        widget.store is PrefsAiAskPromptStore &&
        AiAskPromptSync.instance.isBound) {
      unawaited(_refreshFromServer());
    }
  }

  Future<void> _refreshFromServer() async {
    final changed =
        await AiAskPromptSync.instance.pullFromServer(store: widget.store);
    if (changed && mounted) {
      await _loadPrompts();
    }
  }

  void _dismissForThisAsk() {
    setState(() => _cycle.dismissForThisAsk());
  }

  void _stepPrompt(int delta) {
    setState(() => _cycle.step(delta));
  }

  Future<void> _managePrompts() async {
    await _showPromptManage(
      context,
      store: widget.store,
      initial: _cycle.ordered,
      initialPinnedId: _cycle.savedPinnedId,
      onChanged: (next) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(next, _cycle.savedPinnedId, resetToPin: true);
        });
      },
      onPinnedChanged: (nextPinned) {
        if (!mounted) return;
        setState(() {
          _cycle.applyLoaded(_cycle.ordered, nextPinned, resetToPin: true);
        });
      },
    );
    await _loadPrompts(resetToPin: true);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final steps = theme.textTheme.bodyMedium?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
    );
    final others = _cycle.otherPrompts;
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
                pinnedPrompt: _cycle.activeBody,
                promptPositionLabel: _cycle.positionLabel,
                onStepPrompt: _cycle.canStep ? _stepPrompt : null,
                onClearPinned: _dismissForThisAsk,
                onDraftChanged: (text) => _draft = text,
                onAsk: (q) => Navigator.pop(context, FigureAiAsk(q)),
              ),
              if (others.isNotEmpty) ...[
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final p in others)
                      ActionChip(
                        label: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 480),
                          child: Text(p.body, overflow: TextOverflow.ellipsis),
                        ),
                        onPressed: () {
                          final combined = combineAiAskPrompt(
                            pinnedPrompt: p.body,
                            question: _draft.trim(),
                          );
                          Navigator.pop(context, FigureAiAsk(combined));
                        },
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
    _pinnedId = widget.initialPinnedId;
    _list = orderAiAskPromptsForPin(widget.initial, _pinnedId);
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
    setState(() {
      _pinnedId = next;
      _list = orderAiAskPromptsForPin(_list, next);
    });
    await _persist();
    await widget.store.setPinnedId(next);
    widget.onPinnedChanged?.call(next);
  }

  Future<void> _reorderOthers(int oldIndex, int newIndex) async {
    setState(() {
      _list = reorderNonPinnedPrompts(
        _list,
        pinnedId: _pinnedId,
        oldIndex: oldIndex,
        newIndex: newIndex,
      );
    });
    await _persist();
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

  Widget _buildTrailing(BuildContext context, AiAskPrompt p, bool isPinned) {
    final theme = Theme.of(context);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        IconButton(
          key: ValueKey('prompt_pin_${p.id}'),
          tooltip: isPinned ? '프롬프트 고정 해제' : '대표 프롬프트로 고정',
          icon: Icon(
            isPinned ? Icons.push_pin : Icons.push_pin_outlined,
            color: isPinned ? theme.colorScheme.primary : null,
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
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final pinned = findPinnedAiAskPrompt(_list, _pinnedId);
    final others = [
      for (final p in _list)
        if (pinned == null || p.id != pinned.id) p,
    ];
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
            if (pinned != null)
              Container(
                key: const ValueKey('prompt_manage_pinned_slot'),
                margin: const EdgeInsets.only(bottom: 4),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest.withValues(alpha: 0.55),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: ListTile(
                  contentPadding: const EdgeInsets.only(left: 10, right: 4),
                  leading: Icon(
                    Icons.push_pin,
                    size: 18,
                    color: theme.colorScheme.primary,
                  ),
                  title: Text(
                    pinned.body,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Text(
                    '대표 프롬프트 · 상단 고정 (질문창 시작점)',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.primary,
                    ),
                  ),
                  trailing: _buildTrailing(context, pinned, true),
                ),
              ),
            if (others.length >= 2)
              Padding(
                padding: const EdgeInsets.fromLTRB(4, 4, 4, 2),
                child: Text(
                  '≡ 를 드래그해서 스와이프 순서를 바꿀 수 있어요',
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
            if (others.isNotEmpty)
              ReorderableListView.builder(
                key: const ValueKey('prompt_manage_reorder_list'),
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                buildDefaultDragHandles: false,
                itemCount: others.length,
                onReorder: _reorderOthers,
                itemBuilder: (ctx, index) {
                  final p = others[index];
                  return ListTile(
                    key: ValueKey('prompt_item_${p.id}'),
                    contentPadding: const EdgeInsets.only(left: 4),
                    leading: others.length >= 2
                        ? ReorderableDragStartListener(
                            key: ValueKey('prompt_drag_${p.id}'),
                            index: index,
                            child: Padding(
                              padding: const EdgeInsets.all(6),
                              child: Icon(
                                Icons.drag_handle,
                                size: 20,
                                color: theme.colorScheme.onSurfaceVariant,
                              ),
                            ),
                          )
                        : null,
                    title: Text(
                      p.body,
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                    ),
                    trailing: _buildTrailing(context, p, false),
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}
