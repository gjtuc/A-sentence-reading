import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import 'screens/home_shell.dart';
import 'services/error_reporter.dart';
import 'api/ai_ask_prompt_store.dart';
import 'api/practice_cloud_sync.dart';
import 'services/evidence_bus.dart';
import 'services/notes_local_archive.dart';
import 'state/auth_controller.dart';
import 'state/library_controller.dart';
import 'state/cite_panel_controller.dart';
import 'state/bookmark_controller.dart';
import 'state/annotation_controller.dart';
import 'state/shadowing_controller.dart';
import 'state/theme_controller.dart';
import 'state/translate_controller.dart';
import 'state/tts_controller.dart';
import 'state/web_reading_prefs.dart';
import 'state/reader_prefs.dart';

/// design/472 — the web has no Hangul of its own. Without this it fetches
/// Noto Sans KR in slices while text is shown, and a syllable from a slice not
/// yet loaded is drawn as a box. The phone keeps its system Hangul.
const List<String>? kWebHangulFallback = kIsWeb ? ['NotoSansKR'] : null;

/// Root Material app — brand title 「문장 읽기」.
class SentenceReadingApp extends StatefulWidget {
  const SentenceReadingApp({
    super.key,
    this.auth,
    this.library,
    this.tts,
    this.theme,
    this.shadowing,
    this.translate,
    this.citePanel,
    this.bookmarks,
    this.annotations,
  });

  /// Optional inject for tests (memory session / fake client).
  final AuthController? auth;
  final LibraryController? library;
  final TtsController? tts;
  final ThemeController? theme;
  final ShadowingController? shadowing;
  final TranslateController? translate;
  final CitePanelController? citePanel;
  final BookmarkController? bookmarks;
  final AnnotationController? annotations;

  @override
  State<SentenceReadingApp> createState() => _SentenceReadingAppState();
}

class _SentenceReadingAppState extends State<SentenceReadingApp> {
  late final AuthController _auth = widget.auth ?? AuthController();
  late final LibraryController _library =
      widget.library ?? LibraryController(client: _auth.client);
  late final TtsController _tts =
      widget.tts ?? TtsController(client: _auth.client, library: _library);
  late final ThemeController _theme = widget.theme ?? ThemeController();
  late final ShadowingController _shadowing =
      widget.shadowing ?? ShadowingController();
  late final TranslateController _translate =
      widget.translate ?? TranslateController();
  late final CitePanelController _citePanel =
      widget.citePanel ?? CitePanelController();
  late final BookmarkController _bookmarks =
      widget.bookmarks ?? BookmarkController();
  late final AnnotationController _annotations =
      widget.annotations ?? AnnotationController();
  final NotesLocalArchive _notesArchive = NotesLocalArchive();

  /// design/133 — last uid that owned in-memory library; null after logout wipe.
  String? _boundLibraryUid;

  static const _seed = Color(0xFF1B4F72);

  @override
  void initState() {
    super.initState();
    unawaited(WebReadingPrefs.instance.load());
    unawaited(ReaderPrefs.instance.load());
    // Reuse reporter from main() when injected; otherwise create for tests.
    asrErrorReporter ??= ErrorReporter(client: _auth.client)..install();
    asrEvidenceBus ??= EvidenceBus(client: _auth.client);
    asrEvidenceBus?.attachClient(_auth.client);
    asrPracticeCloudSync ??= PracticeCloudSync();
    asrPracticeCloudSync?.attachClient(_auth.client);
    _auth.bootstrap();
    _theme.bootstrap();
    _tts.bootstrap();
    _bookmarks.attachClient(_auth.client);
    _annotations.attachClient(_auth.client);
    _library.attachBookmarks(_bookmarks);
    _library.attachAnnotations(_annotations);
    _library.attachTranslateEnabled(() => _translate.enabled);
    _auth.addListener(_onAuthPrefs);
    _syncPrefsFromAuth();
  }

  void _onAuthPrefs() => _syncPrefsFromAuth();

  Future<void> _syncPrefsFromAuth() async {
    if (!_auth.isLoggedIn || _auth.user == null) {
      _shadowing.clearSession();
      _shadowing.setServerAvailable(false);
      _shadowing.setGroomingServerEnabled(true);
      _translate.clearSession();
      _citePanel.clearSession();
      _citePanel.setServerAvailable(false);
      _citePanel.setThisPaperServerAvailable(false);
      _bookmarks.clearSession();
      _annotations.clearSession();
      AiAskPromptSync.instance.clearSession();
      asrPracticeCloudSync?.clearSession();
      _notesArchive.bindUid(null);
      // design/133 — AccessWaiting-only shell never mounts LibraryScreen, so
      // screen-local clearAll never runs. Wipe at app root so the next account
      // cannot see papers / resume another user's upload draft.
      _boundLibraryUid = null;
      // design/465 — before auth/status answers (or while it is slow) the user is
      // unknown, not signed out. Wiping then deleted the upload queue at every
      // start, and on the web a second window deleted the first one's files.
      if (_auth.bootstrapping || _auth.sessionRestorePending) return;
      await _library.clearAll();
      return;
    }
    final uid = _auth.user!.uid;
    // WHY: account switch without an empty-user frame must still discard prior UI.
    if (_boundLibraryUid != null && _boundLibraryUid != uid) {
      await _library.clearAll();
    }
    _boundLibraryUid = uid;
    _library.bindFigureDiskUid(uid);
    _notesArchive.bindUid(uid);
    await _shadowing.bindUid(uid);
    await _translate.bindUid(uid);
    await _citePanel.bindUid(uid);
    await _bookmarks.bindUid(uid);
    await _annotations.bindUid(uid);
    AiAskPromptSync.instance.bindClient(_auth.client, uid: uid);
    await asrPracticeCloudSync?.bindUid(uid);
    try {
      final st = await _auth.client.fetchStatus();
      _shadowing.setServerAvailable(st.mobileShadowingPractice);
      _shadowing.setGroomingServerEnabled(st.mobilePracticeGrooming);
      _shadowing.setCycleEvidenceServerEnabled(st.mobilePracticeCycleEvidence);
      _shadowing.setSkillServerEnabled(st.mobilePracticeSkill);
      _shadowing.setSkillCloudSttEnabled(st.mobilePracticeSttCloud);
      _tts.setSkillTier(_tts.skillTier);
      // design/219 — clear sticky voices 401 from cold-start race after login.
      unawaited(_tts.retryVoicesAfterAuth());
      // speak-norm pin for skill spoken cache is applied in practice screen
      _shadowing.setLocalSot(st.shadowingLocalSot);
      _library.setShadowingLocalSot(st.shadowingLocalSot);
      unawaited(_library.setSampleRowShown(st.mobileSampleRow));
      _citePanel.setServerAvailable(st.mobileCiteRefPanel);
      _citePanel.setThisPaperServerAvailable(st.mobileThisPaperPanel);
      _bookmarks.setServerAvailable(st.bookmarksSync);
      asrPracticeCloudSync?.setServerAvailable(st.practiceCloudSync);
      _annotations.setServerAvailable(st.annotationsSync);
      _bookmarks.setLocalSot(st.bookmarksLocalSot);
      _annotations.setLocalSot(st.annotationsLocalSot);
      asrErrorReporter?.setEnabled(
        st.cloudErrorLogs && st.mobileCloudErrorLogs,
      );
      // design/169 — evidence bus kill via status (missing → off).
      asrEvidenceBus?.setEnabled(st.evidenceBus);
      // design/187 — pull migrates once when local SoT; else legacy sync.
      // design/515 — sentence highlights & highlight sync removed; share AI prompts instead.
      unawaited(_bookmarks.pullFromServer());
      unawaited(AiAskPromptSync.instance.pullFromServer());
      unawaited(asrPracticeCloudSync?.ensurePulled(force: true));
      if (st.notesLocalSot) {
        unawaited(
          _notesArchive.migrateFromClient(
            _auth.client,
            notesLocalSot: true,
          ),
        );
      }
    } catch (_) {
      // EDGE: status fail → keep kill closed (no false enable).
      _shadowing.setServerAvailable(false);
      asrEvidenceBus?.setEnabled(false);
    }
  }

  @override
  void dispose() {
    _auth.removeListener(_onAuthPrefs);
    if (widget.auth == null) {
      _auth.dispose();
    }
    // LibraryController does not own the client.
    if (widget.tts == null) {
      _tts.dispose();
    }
    // Theme / Shadowing / Translate have no owned client.
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: kIsWeb
          ? Listenable.merge([_theme, WebReadingPrefs.instance])
          : Listenable.merge([_theme, ReaderPrefs.instance]),
      builder: (context, _) {
        final light = ThemeData(
          colorScheme: ColorScheme.fromSeed(
            seedColor: _seed,
            brightness: Brightness.light,
          ),
          fontFamilyFallback: kWebHangulFallback,
          useMaterial3: true,
        );
        final dark = ThemeData(
          colorScheme: ColorScheme.fromSeed(
            seedColor: _seed,
            brightness: Brightness.dark,
          ),
          fontFamilyFallback: kWebHangulFallback,
          useMaterial3: true,
        );
        // design/475 — one 테마 setting on the web and the phone.
        final choice = kIsWeb
            ? WebReadingPrefs.instance.page
            : phoneThemeChoice(ReaderPrefs.instance.page, _theme.mode);
        final themes = themeForChoice(choice, light: light, dark: dark);
        return MaterialApp(
          title: '문장 읽기',
          debugShowCheckedModeBanner: false,
          themeMode: themes.mode,
          theme: themes.light,
          darkTheme: themes.dark,
          home: HomeShell(
            auth: _auth,
            library: _library,
            tts: _tts,
            theme: _theme,
            shadowing: _shadowing,
            translate: _translate,
            citePanel: _citePanel,
            bookmarks: _bookmarks,
            annotations: _annotations,
          ),
        );
      },
    );
  }
}
