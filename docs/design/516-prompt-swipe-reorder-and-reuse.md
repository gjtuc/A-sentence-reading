# 516 — Swipeable prompt pill, prompt reorder, and same-sentence question reuse

## Why

During presentation practice, a user often rotates through multiple saved
prompts on the same sentence (e.g. delivery script feedback, then Q&A
counter-questions) without wanting to re-speak or re-type their explanation.

## Behavior

1. **Pinned prompt as starting point + swipeable pill**:
   - Opening AI Ask always starts the docked pill on the saved pinned prompt.
   - When 2+ prompts exist, swiping left/right on the pill (or clicking < / >
     on PC) cycles through [pinned, ...others] for **this ask only** without
     overwriting the saved pin.
   - Pressing × on the pill dismisses the prompt for **this ask only**; the
     next AI Ask still starts on the saved pinned prompt.
   - Saved prompts other than the currently active pill prompt stay visible
     below for 1-tap send (combining with any drafted/reused text in the box).
2. **Prompt order in 프롬프트 관리**:
   - The pinned prompt stays locked at the top (position 0).
   - Non-pinned prompts can be reordered via drag handle (≡). The order
     controls pill swipe order and syncs across phone and PC through the
     existing /api/ai-prompts JSON store (design/515).
3. **Same-sentence last question reuse (LastSentenceAiAskMemory)**:
   - In-memory only (cleared on app exit or as soon as the reader moves to
     another sentence/paper).
   - Reopening AI Ask on the same sentence pre-fills the user's last spoken or
     typed explanation so swiping to another prompt and pressing Enter/Send
     immediately re-asks with that explanation.
   - A clear (×) icon empties the input; starting voice input while the
     reused text is untouched replaces it cleanly instead of appending.