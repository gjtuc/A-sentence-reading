/// Local AI-ask prompt templates (design/182) — no server sync.
library;

const kAiAskPromptsPrefsKey = 'asr.ai_ask_prompts.v1';
const kAiAskSeededPrefsKey = 'asr.ai_ask_prompts.seeded_v1';
const kAiAskPinnedPromptIdPrefsKey = 'asr.ai_ask_pinned_prompt_id.v1';
const kAiAskPromptsUpdatedAtPrefsKey = 'asr.ai_ask_prompts.updated_at.v1';

const kAiAskSeedPromptBody = '이 문장에 포함된 단어와 문법을 설명해줘.';

const kAiAskGoogleUrl = 'https://www.google.com/ai';

/// design/419 — Google AI Mode answers a question carried in the address, so
/// nothing has to be pasted. `udm=50` is not documented by Google; when it stops
/// working the copy-and-open path still stands.
const kAiAskModeUrl = 'https://www.google.com/search';

/// Longest address sent; a longer question falls back to the clipboard.
const kAiAskModeMaxUrl = 8000;

/// The question in one line: AI Mode drops line breaks, which would join the
/// sentence's last word to the question's first. The quotes keep them apart.
String aiAskModeQuery({
  required String sentencePlain,
  required String promptBody,
}) {
  String flat(String s) => s.replaceAll(RegExp(r'\s+'), ' ').trim();
  final sentence = flat(sentencePlain);
  final prompt = flat(promptBody);
  if (sentence.isEmpty) return prompt;
  return '"$sentence" $prompt';
}

/// Null when the question is empty or too long for an address.
Uri? aiAskModeUri({
  required String sentencePlain,
  required String promptBody,
}) {
  if (promptBody.trim().isEmpty) return null;
  final uri = Uri.parse(kAiAskModeUrl).replace(queryParameters: {
    'udm': '50',
    'q': aiAskModeQuery(sentencePlain: sentencePlain, promptBody: promptBody),
  });
  return uri.toString().length > kAiAskModeMaxUrl ? null : uri;
}

class AiAskPrompt {
  const AiAskPrompt({
    required this.id,
    required this.body,
    required this.createdAt,
  });

  final String id;
  final String body;
  final String createdAt;

  Map<String, dynamic> toJson() => {
        'id': id,
        'body': body,
        'created_at': createdAt,
      };

  static AiAskPrompt? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final id = '${raw['id'] ?? ''}'.trim();
    final body = '${raw['body'] ?? ''}'.trim();
    final at = '${raw['created_at'] ?? ''}'.trim();
    if (id.isEmpty || body.isEmpty) return null;
    return AiAskPrompt(
      id: id,
      body: body,
      createdAt: at.isEmpty ? DateTime.now().toUtc().toIso8601String() : at,
    );
  }

  AiAskPrompt copyWith({String? body}) {
    return AiAskPrompt(
      id: id,
      body: body ?? this.body,
      createdAt: createdAt,
    );
  }
}

String newAiAskPromptId() =>
    'p_${DateTime.now().toUtc().microsecondsSinceEpoch}';

/// Clipboard payload: sentence, two blank lines, then prompt (182 J9).
String buildAiAskClipboard({
  required String sentencePlain,
  required String promptBody,
}) {
  return '${sentencePlain.trim()}\n\n\n${promptBody.trim()}';
}

/// design/514 — one-line preview of the sentence above the AI ask box:
/// keeps short sentences intact and keeps both ends of long ones.
String aiAskSentencePreview(String sentence, {int maxChars = 68}) {
  final flat = sentence.replaceAll(RegExp(r'\s+'), ' ').trim();
  if (flat.isEmpty || flat.length <= maxChars) return flat;
  const sep = ' … ';
  final budget = maxChars - sep.length;
  if (budget < 8) return '${flat.substring(0, maxChars - 1)}…';
  final headMax = budget ~/ 2;
  final tailMax = budget - headMax;
  var head = flat.substring(0, headMax).trimRight();
  final lastSpace = head.lastIndexOf(' ');
  if (lastSpace > headMax ~/ 2) {
    head = head.substring(0, lastSpace).trimRight();
  }
  var tail = flat.substring(flat.length - tailMax).trimLeft();
  final firstSpace = tail.indexOf(' ');
  if (firstSpace >= 0 && tail.length - firstSpace - 1 >= tailMax ~/ 2) {
    tail = tail.substring(firstSpace + 1).trimLeft();
  }
  return '$head$sep$tail';
}

/// design/514 — join a pinned prompt ahead of the live question.
/// Leaving [question] blank sends the pinned prompt on its own.
String combineAiAskPrompt({
  String? pinnedPrompt,
  required String question,
}) {
  final pin = (pinnedPrompt ?? '').trim();
  final q = question.trim();
  if (pin.isEmpty) return q;
  if (q.isEmpty) return pin;
  return '$pin\n\n$q';
}

/// design/514 — resolve the pinned prompt from the saved list (null if removed).
AiAskPrompt? findPinnedAiAskPrompt(
  List<AiAskPrompt> prompts,
  String? pinnedId,
) {
  final id = (pinnedId ?? '').trim();
  if (id.isEmpty) return null;
  for (final p in prompts) {
    if (p.id == id) return p;
  }
  return null;
}

/// design/516 — canonical display & swipe order: pinned prompt first (if any),
/// followed by the remaining prompts in the user's saved order.
List<AiAskPrompt> orderAiAskPromptsForPin(
  List<AiAskPrompt> prompts,
  String? pinnedId,
) {
  final pinned = findPinnedAiAskPrompt(prompts, pinnedId);
  if (pinned == null) return List.of(prompts);
  return [
    pinned,
    for (final p in prompts)
      if (p.id != pinned.id) p,
  ];
}

/// design/516 — wrap-around step helper for swiping the prompt pill.
int stepPromptCycleIndex({
  required int current,
  required int count,
  required int delta,
}) {
  if (count <= 0) return 0;
  return ((current + delta) % count + count) % count;
}

/// design/516 — reorder only non-pinned prompts while keeping any pinned
/// prompt locked at index 0. [oldIndex] and [newIndex] are indices within the
/// non-pinned slice (matching Flutter's ReorderableListView semantics).
List<AiAskPrompt> reorderNonPinnedPrompts(
  List<AiAskPrompt> prompts, {
  required String? pinnedId,
  required int oldIndex,
  required int newIndex,
}) {
  final ordered = orderAiAskPromptsForPin(prompts, pinnedId);
  final pinned = findPinnedAiAskPrompt(ordered, pinnedId);
  final others = [
    for (final p in ordered)
      if (pinned == null || p.id != pinned.id) p,
  ];
  if (oldIndex < 0 || oldIndex >= others.length) return ordered;
  var target = newIndex;
  if (target > oldIndex) target -= 1;
  if (target < 0) target = 0;
  if (target >= others.length) target = others.length - 1;
  final moved = others.removeAt(oldIndex);
  others.insert(target, moved);
  return [
    if (pinned != null) pinned,
    ...others,
  ];
}

/// design/516 — in-memory recall of the user's last typed/spoken explanation
/// while staying on the same sentence without leaving or closing the app.
class LastSentenceAiAskMemory {
  LastSentenceAiAskMemory._();

  static final LastSentenceAiAskMemory instance = LastSentenceAiAskMemory._();

  String? _paperId;
  int? _sentenceIndex;
  String? _sentencePlain;
  String _question = '';

  /// Clears stored text as soon as the reader leaves this sentence/paper,
  /// so navigating away and returning starts fresh.
  void syncScope({
    required String? paperId,
    required int? sentenceIndex,
  }) {
    if (_paperId == null) return;
    if (_paperId != paperId || _sentenceIndex != sentenceIndex) {
      clear();
    }
  }

  void remember({
    required String paperId,
    required int sentenceIndex,
    required String sentencePlain,
    required String userQuestion,
  }) {
    final q = userQuestion.trim();
    if (q.isEmpty) {
      clear();
      return;
    }
    _paperId = paperId;
    _sentenceIndex = sentenceIndex;
    _sentencePlain = sentencePlain;
    _question = q;
  }

  String questionFor({
    required String paperId,
    required int sentenceIndex,
    required String sentencePlain,
  }) {
    if (_paperId != paperId ||
        _sentenceIndex != sentenceIndex ||
        _sentencePlain != sentencePlain) {
      return '';
    }
    return _question;
  }

  void clear() {
    _paperId = null;
    _sentenceIndex = null;
    _sentencePlain = null;
    _question = '';
  }
}

/// design/515 — remote snapshot returned by GET / PUT `/api/ai-prompts`.
class AiPromptsRemote {
  const AiPromptsRemote({
    required this.hasData,
    required this.prompts,
    required this.pinnedId,
    required this.updatedAt,
    this.applied = true,
  });

  final bool hasData;
  final List<AiAskPrompt> prompts;
  final String? pinnedId;
  final String? updatedAt;
  final bool applied;

  static AiPromptsRemote fromJson(Map<String, dynamic> body) {
    final out = <AiAskPrompt>[];
    final raw = body['prompts'];
    if (raw is List) {
      for (final item in raw) {
        final p = AiAskPrompt.fromJson(item);
        if (p != null) out.add(p);
      }
    }
    final pinRaw = body['pinned_id'];
    final pin = pinRaw is String && pinRaw.trim().isNotEmpty ? pinRaw.trim() : null;
    final atRaw = body['updated_at'];
    final at = atRaw is String && atRaw.trim().isNotEmpty ? atRaw.trim() : null;
    final hasData = body.containsKey('has_data') ? body['has_data'] == true : at != null;
    return AiPromptsRemote(
      hasData: hasData,
      prompts: out,
      pinnedId: pin,
      updatedAt: at,
      applied: body['applied'] != false,
    );
  }
}
