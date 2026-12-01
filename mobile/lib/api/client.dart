/// Thin HTTP client for the existing Cloud Run FastAPI surface.
///
/// Auth (email·Google·Kakao) · library · reader · TTS (0.2.75 · design/61-65).
///
/// WHY separate from UI: screens must not know cookie jars / timeouts;
/// cookie persistence stays in this layer (design/33).
library;

import 'dart:async';
import 'upload_limits.dart';
import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import '../config.dart';
import '../services/app_foreground.dart';
import '../services/evidence_bus.dart';
import 'auth_models.dart';
import 'paper_models.dart';
import 'reading_models.dart';
import 'sample_take_tag.dart';
import 'session_store.dart';
import 'tts_models.dart';
import 'voice_ask_models.dart';
import '../practice_rhythm/follow_span.dart';
import '../services/figure_png_cache.dart';
import 'oauth_models.dart';
import 'access_models.dart';
import 'ai_ask_prompt_models.dart';
import 'ingest_models.dart';

/// design/85 · 405 — which page the emailed login link opens: the Android app
/// (deep link) or the web app under /app/.
const String kMagicLinkClient = kIsWeb ? 'web_app' : 'android';

/// design/169g — snake-safe message fingerprint for progress_view (no paper text).
String _progressMsgHash(String msg) {
  final digest = sha256.convert(utf8.encode(msg));
  return 'h_${digest.toString().substring(0, 12)}';
}

/// Parsed `/api/status` JSON (subset used by the mobile shell).
class AsrStatus {
  AsrStatus({
    required this.ok,
    required this.version,
    required this.pipeline,
    this.mobileFlutterScaffold = false,
    this.mobileAndroidPlatform = false,
    this.mobileEmailAuth = false,
    this.mobileLibrary = false,
    this.mobileReader = false,
    this.mobileTts = false,
    this.mobileOauth = false,
    this.mobileTheme = false,
    this.mobileAccessGate = false,
    this.mobileUpload = false,
    this.mobileUploadBackground = false,
    this.mobileUploadInterruptResume = false,
    this.mobileUploadWorkmanager = false,
    this.mobileEmailMagicLink = true,
    // design/79 — missing key → off (fail-closed; practice not ready by default).
    this.mobileShadowingPractice = false,
    this.mobileShadowingChunks = false,
    this.mobileShadowingPracticeLoop = false,
    // design/208 — missing key → on; explicit false kills process grooming.
    this.mobilePracticeGrooming = true,
    // design/267 — missing key → on; explicit false kills density rate bias.
    this.mobilePracticeRateBias = true,
    // design/209 — missing key → on; explicit false kills cycle wide evidence.
    this.mobilePracticeCycleEvidence = false,
    // design/212 — missing → on; explicit false kills.
    this.mobilePracticeSkill = true,
    this.mobilePracticeSttCloud = true,
    this.mobilePracticeSkillEvidence = true,
    // design/364 - missing key means hidden. The calibration row is a tool, not
    // something to read with, and it cannot be deleted from the library.
    this.mobileSampleRow = false,
    this.ttsSpeakNorm = 'v6',
    // design/83 — missing key → on (fail-closed; require login).
    this.mobileLoginRequired = true,
    // design/84 — missing key → on (fail-closed; waiting shell).
    this.mobileAccessWaitingUx = true,
    // design/123 — missing key → fail-closed (refuse bad progress).
    this.progressFailClosed = true,
    // design/28 · 124 — missing key → on (show Fig chips when server advertises).
    this.figRefHints = true,
    // design/183 — missing key → on; explicit false kills Intro layout auto.
    this.readerLayoutAuto = true,
    // design/185 — Phase 1 store advertisement; wipe behind paper_local_sot.
    this.paperLocalSot = false,
    this.paperLocalSotPhase = 0,
    this.paperDiskStore = false,
    this.paperHandoff = false,
    // design/186 — missing → off until server advertises.
    this.transferPack = false,
    this.transferPackPieceMax = 4 * 1024 * 1024,
    // design/130 — missing key → on (report); explicit false kills.
    this.cloudErrorLogs = true,
    this.mobileCloudErrorLogs = true,
    // design/131 — missing → full captions; explicit false restores 2-line ….
    this.captionFullText = true,
    // design/132 — missing → on; explicit false kills cancel UI.
    this.mobileIngestCancel = true,
    // design/134 — missing → on; explicit false skips upload hang watchdog.
    this.mobileIngestUploadHang = true,
    this.ingestHangStallSeconds = 180,
    // design/148 — missing key → on; explicit false kills mobile cite panel.
    this.mobileCiteRefPanel = true,
    this.mobileThisPaperPanel = true,
    // design/251 — missing key → on; explicit false kills mate fetch.
    this.mobileMateDirectFetch = true,
    this.citeRefOpen = true,
    // design/149 — missing key → on; caption in composite PNG, hide under-image Text.
    this.figureCaptionInImage = true,
    this.mobileFigureCaptionInImage = true,
    this.bookmarksSync = false,
    this.practiceCloudSync = false,
    this.annotationsSync = false,
    this.bookmarksLocalSot = false,
    this.annotationsLocalSot = false,
    this.shadowingLocalSot = false,
    this.notesLocalSot = false,
    this.mobileApkUrl = '',
    this.helperDownloadUrl = '',
    this.helperStoreUrl = '',
    // design/169 — missing → off (fail-closed; no client evidence spam).
    this.evidenceBus = false,
  });

  /// Tolerant parse: missing keys become empty strings / false — never throw on
  /// partial JSON (edge: older Cloud Run without newer flags).
  factory AsrStatus.fromJson(Map<String, dynamic> json) {
    return AsrStatus(
      ok: json['ok'] == true,
      version: '${json['version'] ?? ''}',
      pipeline: '${json['pipeline'] ?? json['pipeline_version'] ?? ''}',
      mobileFlutterScaffold: json['mobile_flutter_scaffold'] == true,
      mobileAndroidPlatform: json['mobile_android_platform'] == true,
      mobileEmailAuth: json['mobile_email_auth'] == true,
      mobileLibrary: json['mobile_library'] == true,
      mobileReader: json['mobile_reader'] == true,
      mobileTts: json['mobile_tts'] == true,
      mobileOauth: json['mobile_oauth'] == true,
      mobileTheme: json['mobile_theme'] == true,
      mobileAccessGate: json['mobile_access_gate'] == true || json['access_gate'] == true,
      mobileUpload: json['mobile_upload'] == true,
      // design/74 — kill switch only when server sends false.
      // Missing key (pre-0.2.91): allow FG so sideload E2E works before CD.
      mobileUploadBackground: json.containsKey('mobile_upload_background')
          ? json['mobile_upload_background'] == true
          : true,
      // design/75 — missing key → on (sideload before CD); explicit false kills.
      mobileUploadInterruptResume:
          json.containsKey('mobile_upload_interrupt_resume')
              ? json['mobile_upload_interrupt_resume'] == true
              : true,
      // design/76 — missing key → on; explicit false kills WorkManager enqueue.
      mobileUploadWorkmanager: json.containsKey('mobile_upload_workmanager')
          ? json['mobile_upload_workmanager'] == true
          : true,
      // design/77 — missing key → on; explicit false hides magic-link UI.
      mobileEmailMagicLink: json.containsKey('mobile_email_magic_link')
          ? json['mobile_email_magic_link'] == true
          : true,
      // design/79 — missing / false → opt-in UI disabled (server kill).
      mobileShadowingPractice: json['mobile_shadowing_practice'] == true ||
          json['shadowing_practice'] == true,
      mobileShadowingChunks: json['mobile_shadowing_chunks'] == true ||
          json['shadowing_chunks'] == true,
      mobileShadowingPracticeLoop: json['mobile_shadowing_practice_loop'] == true ||
          json['shadowing_practice_loop'] == true,
      // design/208 — missing key → on; explicit false kills.
      mobilePracticeGrooming: json.containsKey('mobile_practice_grooming')
          ? json['mobile_practice_grooming'] == true
          : (json.containsKey('practice_grooming')
              ? json['practice_grooming'] == true
              : true),
      // design/267 — missing key → on; explicit false kills.
      mobilePracticeRateBias: json.containsKey('mobile_practice_rate_bias')
          ? json['mobile_practice_rate_bias'] == true
          : (json.containsKey('practice_rate_bias')
              ? json['practice_rate_bias'] == true
              : true),
      // design/209 KILLED — always false; ignore status / env re-enable.
      mobilePracticeCycleEvidence: false,
      mobilePracticeSkill: json.containsKey('mobile_practice_skill')
          ? json['mobile_practice_skill'] == true
          : (json.containsKey('practice_skill')
              ? json['practice_skill'] == true
              : true),
      mobilePracticeSttCloud: json.containsKey('mobile_practice_stt_cloud')
          ? json['mobile_practice_stt_cloud'] == true
          : (json.containsKey('practice_stt_cloud')
              ? json['practice_stt_cloud'] == true
              : true),
      mobilePracticeSkillEvidence: json.containsKey('mobile_practice_skill_evidence')
          ? json['mobile_practice_skill_evidence'] == true
          : (json.containsKey('practice_skill_evidence')
              ? json['practice_skill_evidence'] == true
              : true),
      ttsSpeakNorm: '${json['tts_speak_norm'] ?? 'v6'}',
      // design/83 — missing key → require login (fail-closed).
      mobileLoginRequired: json.containsKey('mobile_login_required')
          ? json['mobile_login_required'] == true
          : (json.containsKey('login_required')
              ? json['login_required'] == true
              : true),
      // design/84 — missing key → waiting UX on.
      mobileAccessWaitingUx: json.containsKey('mobile_access_waiting_ux')
          ? json['mobile_access_waiting_ux'] == true
          : (json.containsKey('access_waiting_ux')
              ? json['access_waiting_ux'] == true
              : true),
      // design/123 — missing key → fail-closed; explicit false enables clamp kill.
      progressFailClosed: json.containsKey('progress_fail_closed')
          ? json['progress_fail_closed'] == true
          : true,
      // design/124 — missing key → show chips; explicit false hides (server kill).
      figRefHints: json.containsKey('fig_ref_hints')
          ? json['fig_ref_hints'] == true
          : true,
      readerLayoutAuto: json.containsKey('reader_layout_auto')
          ? json['reader_layout_auto'] == true
          : true,
      paperLocalSot: json['paper_local_sot'] == true,
      paperLocalSotPhase: () {
        final v = json['paper_local_sot_phase'];
        if (v is int) return v;
        if (v is num) return v.toInt();
        return int.tryParse('$v') ?? 0;
      }(),
      paperDiskStore: json['paper_disk_store'] == true,
      paperHandoff: json['paper_handoff'] == true,
      transferPack: json['transfer_pack'] == true,
      transferPackPieceMax: () {
        final v = json['transfer_pack_piece_max'];
        if (v is int) return v.clamp(256 * 1024, 16 * 1024 * 1024);
        if (v is num) return v.toInt().clamp(256 * 1024, 16 * 1024 * 1024);
        return int.tryParse('$v')?.clamp(256 * 1024, 16 * 1024 * 1024) ??
            (4 * 1024 * 1024);
      }(),
      // design/130 — missing → on; explicit false kills reporting.
      cloudErrorLogs: json.containsKey('cloud_error_logs')
          ? json['cloud_error_logs'] == true
          : true,
      mobileCloudErrorLogs: json.containsKey('mobile_cloud_error_logs')
          ? json['mobile_cloud_error_logs'] == true
          : (json.containsKey('cloud_error_logs')
              ? json['cloud_error_logs'] == true
              : true),
      // design/131 — missing → full; explicit false restores ellipsis.
      captionFullText: json.containsKey('caption_full_text')
          ? json['caption_full_text'] == true
          : true,
      // design/132 — missing → on; explicit false kills cancel.
      mobileIngestCancel: json.containsKey('mobile_ingest_cancel')
          ? json['mobile_ingest_cancel'] == true
          : (json.containsKey('ingest_cancel')
              ? json['ingest_cancel'] == true
              : true),
      // design/134 — missing → on; explicit false kills upload hang.
      mobileIngestUploadHang: json.containsKey('mobile_ingest_upload_hang')
          ? json['mobile_ingest_upload_hang'] == true
          : (json.containsKey('ingest_upload_hang')
              ? json['ingest_upload_hang'] == true
              : true),
      ingestHangStallSeconds: () {
        final raw = json['ingest_hang_stall_seconds'];
        if (raw is int) return raw.clamp(5, 3600);
        if (raw is num) return raw.toInt().clamp(5, 3600);
        final p = int.tryParse('$raw');
        return (p ?? 180).clamp(5, 3600);
      }(),
      // design/148 — missing → on; explicit false kills panel.
      mobileCiteRefPanel: json.containsKey('mobile_cite_ref_panel')
          ? json['mobile_cite_ref_panel'] == true
          : true,
      mobileThisPaperPanel: json.containsKey('mobile_this_paper_panel')
          ? json['mobile_this_paper_panel'] == true
          : true,
      mobileMateDirectFetch: json.containsKey('mobile_mate_direct_fetch')
          ? json['mobile_mate_direct_fetch'] == true
          : (json.containsKey('mate_direct_fetch')
              ? json['mate_direct_fetch'] == true
              : true),
      citeRefOpen: json.containsKey('cite_ref_open')
          ? json['cite_ref_open'] == true
          : true,
      figureCaptionInImage: json.containsKey('figure_caption_in_image')
          ? json['figure_caption_in_image'] == true
          : true,
      mobileFigureCaptionInImage: json.containsKey('mobile_figure_caption_in_image')
          ? json['mobile_figure_caption_in_image'] == true
          : (json.containsKey('figure_caption_in_image')
              ? json['figure_caption_in_image'] == true
              : true),
      bookmarksSync: () {
        final gcs = json['gcs'];
        if (gcs is Map && gcs.containsKey('bookmarks_sync')) {
          return gcs['bookmarks_sync'] == true;
        }
        return json['bookmarks_sync'] == true;
      }(),
      practiceCloudSync: () {
        final gcs = json['gcs'];
        if (gcs is Map && gcs.containsKey('practice_cloud_sync')) {
          return gcs['practice_cloud_sync'] == true;
        }
        return json['practice_cloud_sync'] == true;
      }(),
      annotationsSync: () {
        final gcs = json['gcs'];
        if (gcs is Map && gcs.containsKey('annotations_sync')) {
          return gcs['annotations_sync'] == true;
        }
        return json['annotations_sync'] == true;
      }(),
      bookmarksLocalSot: json['bookmarks_local_sot'] == true,
      annotationsLocalSot: json['annotations_local_sot'] == true,
      shadowingLocalSot: json['shadowing_local_sot'] == true,
      mobileSampleRow: json['mobile_sample_row'] == true,
      notesLocalSot: json['notes_local_sot'] == true,
      mobileApkUrl: '${json['mobile_apk_url'] ?? ''}'.trim(),
      helperDownloadUrl: '${json['helper_download_url'] ?? ''}'.trim(),
      helperStoreUrl: '${json['helper_store_url'] ?? ''}'.trim(),
      // design/169 — missing → off; explicit true enables EvidenceBus flush.
      evidenceBus: json['evidence_bus'] == true,
    );
  }

  final bool ok;
  final String version;
  final String pipeline;
  final bool mobileFlutterScaffold;
  final bool mobileAndroidPlatform;
  final bool mobileEmailAuth;
  final bool mobileLibrary;
  final bool mobileReader;
  final bool mobileTts;
  final bool mobileOauth;
  final bool mobileTheme;
  final bool mobileAccessGate;
  final bool mobileUpload;
  final bool mobileUploadBackground;
  final bool mobileUploadInterruptResume;
  final bool mobileUploadWorkmanager;
  final bool mobileEmailMagicLink;
  final bool mobileShadowingPractice;
  final bool mobileShadowingChunks;
  final bool mobileShadowingPracticeLoop;
  final bool mobilePracticeGrooming;
  /// design/267 — density→in-tier rate bias.
  final bool mobilePracticeRateBias;
  final bool mobilePracticeCycleEvidence;
  final bool mobilePracticeSkill;
  final bool mobilePracticeSttCloud;
  final bool mobilePracticeSkillEvidence;
  final String ttsSpeakNorm;
  final bool mobileLoginRequired;
  final bool mobileAccessWaitingUx;
  final bool progressFailClosed;
  final bool figRefHints;
  /// design/183 — auto sentenceOnly/split from first Fig/Table chip.
  final bool readerLayoutAuto;
  final bool paperLocalSot;
  final int paperLocalSotPhase;
  final bool paperDiskStore;
  final bool paperHandoff;
  final bool transferPack;
  final int transferPackPieceMax;
  // design/130 — missing key → on; explicit false kills client reporting.
  final bool cloudErrorLogs;
  final bool mobileCloudErrorLogs;
  // design/131 — missing → full; explicit false restores 2-line ellipsis.
  final bool captionFullText;
  // design/132 — missing → on; explicit false hides cancel.
  final bool mobileIngestCancel;
  // design/134 — upload/ingest no-progress hang.
  final bool mobileIngestUploadHang;
  final int ingestHangStallSeconds;
  // design/148 — mobile References panel kill switch.
  final bool mobileCiteRefPanel;
  // design/157 — Title section this-paper row kill switch.
  final bool mobileThisPaperPanel;
  // design/251 — mate direct fetch kill switch.
  final bool mobileMateDirectFetch;
  final bool citeRefOpen;
  // design/149 — composite PNG; hide under-image caption when true.
  final bool figureCaptionInImage;
  final bool mobileFigureCaptionInImage;
  final bool bookmarksSync;
  final bool practiceCloudSync;
  final bool annotationsSync;
  final bool bookmarksLocalSot;
  final bool annotationsLocalSot;
  final bool shadowingLocalSot;

  /// design/364 - show the calibration sample row in the library.
  final bool mobileSampleRow;
  final bool notesLocalSot;
  /// design/161 — public GCS APK URL when configured on server.
  final String mobileApkUrl;
  /// design/495 — the PC helper download (논문 전송 도우미).
  final String helperDownloadUrl;

  /// design/497 — Microsoft Store page of the helper, empty until it is listed.
  final String helperStoreUrl;
  /// design/169 — agent evidence bus (no UI).
  final bool evidenceBus;
}

/// `/api/practice/*/sync` result (design/250).
class PracticeSyncResult {
  const PracticeSyncResult({
    required this.available,
    this.store,
    this.needsAuth = false,
    this.message,
  });

  final bool available;
  final Map<String, dynamic>? store;
  final bool needsAuth;
  final String? message;
}

/// `/api/bookmarks/sync` result.
class BookmarksSyncResult {
  const BookmarksSyncResult({
    required this.available,
    this.store,
    this.needsAuth = false,
    this.message,
  });

  final bool available;
  final Map<String, dynamic>? store;
  final bool needsAuth;
  final String? message;
}

/// `/api/annotations/sync` result (design/166).
class AnnotationsSyncResult {
  const AnnotationsSyncResult({
    required this.available,
    this.store,
    this.needsAuth = false,
    this.message,
  });

  final bool available;
  final Map<String, dynamic>? store;
  final bool needsAuth;
  final String? message;
}

/// `/api/notes/sync` result (design/187 migrate pull).
class NotesSyncResult {
  const NotesSyncResult({
    required this.available,
    this.store,
    this.needsAuth = false,
    this.message,
  });

  final bool available;
  final Map<String, dynamic>? store;
  final bool needsAuth;
  final String? message;
}


/// design/251 — `/api/mate/resolve` candidate meta (no PDF bytes).
class MateResolveResult {
  MateResolveResult({
    required this.ok,
    this.enabled = true,
    this.candidates = const [],
    this.fallbackBrowser = '',
    this.siStatus = 'unknown',
    this.error = '',
    this.message = '',
  });

  factory MateResolveResult.fromJson(Map<String, dynamic> json) {
    final raw = json['candidates'];
    final list = <Map<String, dynamic>>[];
    if (raw is List) {
      for (final e in raw) {
        if (e is Map) list.add(Map<String, dynamic>.from(e));
      }
    }
    final si = '${json['si_status'] ?? 'unknown'}'.trim().toLowerCase();
    return MateResolveResult(
      ok: json['ok'] == true,
      enabled: json.containsKey('enabled') ? json['enabled'] == true : true,
      candidates: list,
      fallbackBrowser: '${json['fallback_browser'] ?? ''}'.trim(),
      siStatus: (si == 'absent' || si == 'available' || si == 'unknown')
          ? si
          : 'unknown',
      error: '${json['error'] ?? ''}'.trim(),
      message: '${json['message'] ?? ''}'.trim(),
    );
  }

  final bool ok;
  final bool enabled;
  final List<Map<String, dynamic>> candidates;
  final String fallbackBrowser;
  final String siStatus;
  final String error;
  final String message;
}

/// `/api/cite/resolve` result (design/41 · 148).
class CiteResolveResult {
  CiteResolveResult({
    required this.ok,
    this.url = '',
    this.source = '',
    this.doi = '',
    this.title = '',
    this.error = '',
    this.message = '',
  });

  factory CiteResolveResult.fromJson(Map<String, dynamic> json) {
    return CiteResolveResult(
      ok: json['ok'] == true,
      url: '${json['url'] ?? ''}'.trim(),
      source: '${json['source'] ?? ''}'.trim(),
      doi: '${json['doi'] ?? ''}'.trim(),
      title: '${json['title'] ?? ''}'.trim(),
      error: '${json['error'] ?? ''}'.trim(),
      message: '${json['message'] ?? ''}'.trim(),
    );
  }

  final bool ok;
  final String url;
  final String source;
  final String doi;
  final String title;
  final String error;
  final String message;
}

class AsrClient {
  AsrClient({
    AsrConfig? config,
    http.Client? httpClient,
    SessionStore? sessionStore,
  })  : _config = config ?? AsrConfig(),
        _http = httpClient ?? http.Client(),
        _sessions = sessionStore ?? PrefsSessionStore();

  final AsrConfig _config;
  final http.Client _http;
  final SessionStore _sessions;
  String lastHeardPhones = '';
  /// design/382 — the score each word is judged by, in hundredths, in the order
  /// the reference sounds were sent, with `-` where the word could not be asked
  /// about. Every reference sound is worth up to 1 by how sure the model is of
  /// it, over the longer of the reference and what the reader actually said.
  String lastSlotSym = '';

  /// design/381 — each word's plain mean certainty in hundredths. Not the
  /// verdict; it says why a word scored what it did.
  String lastSlotSure = '';

  /// design/381 — each word's least certain sound, in ten-thousandths. A word
  /// can average well while holding a sound the reader simply did not make, and
  /// that is the case the counting rule cannot see at all.
  String lastSlotFloor = '';

  /// design/382 — how many sounds the reader made where the reference had its
  /// own. More than the reference means the divisor grew.
  String lastSlotSaid = '';

  /// design/384 — every reference sound's certainty, words barred
  /// apart and sounds inside a word spaced: `95 88 11|76 80|-`.
  String lastSlotEach = '';

  /// design/388 — stage one's pairs: `95:88 30:4,60:61|-`, native then reader.
  String lastSlotTop = '';
  String lastSureCode = 'none';
  int lastWaveformPhones = -1;
  int lastFillerDropped = -1;
  String lastHearCode = 'none';
  String lastHearDetail = 'none';
  String lastWarmDetail = 'none';
  final FigurePngCache _figurePng = FigurePngCache();

  /// Test / UI access to the same store the client mutates.
  SessionStore get sessionStore => _sessions;

  Uri _uri(String path) {
    final p = path.startsWith('/') ? path : '/$path';
    return Uri.parse('${_config.effectiveBaseUrl}$p');
  }

  Future<Map<String, String>> _headers({bool jsonBody = false}) async {
    final h = <String, String>{};
    if (jsonBody) {
      h['Content-Type'] = 'application/json; charset=utf-8';
      h['Accept'] = 'application/json';
    }
    final token = await _sessions.readToken();
    // design/405 — a browser refuses a Cookie header; same-origin calls send its own.
    if (!kIsWeb && token != null && token.isNotEmpty) {
      h['Cookie'] = '$kAsrSessionCookieName=$token';
    }
    return h;
  }

  Future<bool> _hasSessionToken() async {
    final token = await _sessions.readToken();
    return token != null && token.isNotEmpty;
  }

  Future<void> _captureSession(http.Response res) async {
    // package:http exposes a single set-cookie string (may join multiples).
    final setCookie = res.headers['set-cookie'];
    final parsed = parseAsrSessionCookie(setCookie);
    if (parsed != null) {
      await _sessions.writeToken(parsed);
    }
  }

  void _breadcrumbApiFail(String route, int status, String message) {
    // WHY: evidence POST fail must not recurse into evidence emit.
    final r = route.trim().toLowerCase();
    if (r.contains('evidence')) return;
    final msg = message.length > 200 ? message.substring(0, 200) : message;
    asrEvidenceBus?.record(
      status == 504 ? 'client_api_timeout' : 'client_api_fail',
      severity: 'error',
      route: route,
      httpStatus: status,
      message: msg,
      ok: false,
    );
  }

  /// design/169c — TimeoutException must carry a stable snake route.
  void _breadcrumbTimeout(String route, Object error) {
    final r = route.trim().toLowerCase();
    if (r.contains('evidence')) return;
    final msg = error.toString();
    asrEvidenceBus?.record(
      'client_api_timeout',
      severity: 'error',
      route: route,
      message: msg.length > 200 ? msg.substring(0, 200) : msg,
      ok: false,
      code: 'timeout',
    );
  }

  Map<String, dynamic> _decodeObject(http.Response res, String label) {
    if (res.statusCode < 200 || res.statusCode >= 300) {
      String detail = '$label HTTP ${res.statusCode}';
      try {
        final body = jsonDecode(res.body);
        if (body is Map && body['message'] != null) {
          detail = '${body['message']}';
        } else if (body is Map && body['error'] != null) {
          detail = '${body['error']}';
        }
      } catch (_) {
        // EDGE: HTML / empty error pages
      }
      _breadcrumbApiFail(label, res.statusCode, detail);
      throw AsrApiException(detail, res.statusCode);
    }
    final body = jsonDecode(res.body);
    if (body is! Map<String, dynamic>) {
      if (body is Map) {
        return Map<String, dynamic>.from(body);
      }
      _breadcrumbApiFail(label, res.statusCode, '$label body is not a JSON object');
      throw AsrApiException('$label body is not a JSON object', res.statusCode);
    }
    return body;
  }

  /// GET /api/status — health / version probe for the home shell.
  /// Screens ask for this on their own, so a burst of opens used to wake the
  /// server once per screen. Calls inside [kStatusShareWindow] share one answer.
  static const Duration kStatusShareWindow = Duration(seconds: 10);
  Future<AsrStatus>? _statusInFlight;
  AsrStatus? _statusLast;
  DateTime? _statusAt;

  Future<AsrStatus> fetchStatus({bool fresh = false}) async {
    if (!fresh) {
      final last = _statusLast;
      final at = _statusAt;
      if (last != null &&
          at != null &&
          DateTime.now().difference(at) < kStatusShareWindow) {
        return last;
      }
      final pending = _statusInFlight;
      if (pending != null) return pending;
    }
    final call = _fetchStatusOnce();
    _statusInFlight = call;
    try {
      final st = await call;
      _statusLast = st;
      _statusAt = DateTime.now();
      return st;
    } finally {
      if (_statusInFlight == call) _statusInFlight = null;
    }
  }

  Future<AsrStatus> _fetchStatusOnce() async {
    try {
      final res = await _http
          .get(_uri('/api/status'), headers: await _headers())
          .timeout(const Duration(seconds: 20));
      final map = _decodeObject(res, 'status');
      return AsrStatus.fromJson(map);
    } on TimeoutException catch (e) {
      _breadcrumbTimeout('status', e);
      rethrow;
    }
  }

  /// GET /api/auth/status — session restore / provider flags.
  ///
  /// design/0.3.123 — 45s (cold start / Cloud Run busy); other APIs stay 20s.
  Future<AsrAuthStatus> fetchAuthStatus() async {
    try {
      final res = await _http
          .get(_uri('/api/auth/status'), headers: await _headers())
          .timeout(const Duration(seconds: 45));
      await _captureSession(res);
      final map = _decodeObject(res, 'auth_status');
      return AsrAuthStatus.fromJson(map);
    } on TimeoutException catch (e) {
      _breadcrumbTimeout('auth_status', e);
      rethrow;
    }
  }


  /// POST /api/auth/google — real id_token verification on server (design/23·65).
  Future<AsrUser> loginGoogle({required String credential, String mode = 'login'}) async {
    if (!isUsableGoogleCredential(credential)) {
      throw AsrApiException('invalid_token', 401);
    }
    final res = await _http
        .post(
          _uri('/api/auth/google'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'credential': credential.trim(),
            'mode': mode.trim().isEmpty ? 'login' : mode.trim(),
          }),
        )
        .timeout(const Duration(seconds: 30));
    await _captureSession(res);
    final map = _decodeObject(res, 'auth/google');
    final userRaw = map['user'];
    final user = AsrUser.fromJson(
      userRaw is Map ? Map<String, dynamic>.from(userRaw) : null,
    );
    if (user.isEmpty) {
      throw AsrApiException('google login returned empty user', res.statusCode);
    }
    return user;
  }

  /// Persist a session token from Kakao / magic mobile deep link (no Set-Cookie path).
  Future<AsrUser> applySessionToken(String token) async {
    final t = token.trim();
    if (t.isEmpty || t.toLowerCase() == 'deleted') {
      throw AsrApiException('missing_session', 401);
    }
    await _sessions.writeToken(t);
    final st = await fetchAuthStatus();
    final u = st.user;
    if (u == null || u.isEmpty) {
      await _sessions.clear();
      throw AsrApiException('session not accepted', 401);
    }
    return u;
  }

  /// POST /api/auth/unlink — design/146a · session uid only (no body user_id).
  Future<AsrUser> unlinkProvider(String provider) async {
    final p = provider.trim().toLowerCase();
    if (p.isEmpty) {
      throw AsrApiException('invalid', 400);
    }
    final res = await _http
        .post(
          _uri('/api/auth/unlink'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'provider': p}),
        )
        .timeout(const Duration(seconds: 30));
    await _captureSession(res);
    final map = _decodeObject(res, 'auth/unlink');
    final userRaw = map['user'];
    final user = AsrUser.fromJson(
      userRaw is Map ? Map<String, dynamic>.from(userRaw) : null,
    );
    if (user.isEmpty) {
      throw AsrApiException('unlink returned empty user', res.statusCode);
    }
    return user;
  }

  /// Authenticated Kakao link start — Cookie required (Custom Tab has none).
  ///
  /// WHY: GET …/kakao/start?mode=link embeds link_uid in OAuth state from session.
  /// Returns the authorize URL (Location) without following the redirect.
  Future<String> resolveKakaoLinkAuthorizeUrl() async {
    final req = http.Request(
      'GET',
      _uri('/api/auth/kakao/start').replace(
        queryParameters: const {'mode': 'link', 'mobile': '1'},
      ),
    );
    // WHY: default followRedirects=true would consume 302 and hide Location.
    req.followRedirects = false;
    req.headers.addAll(await _headers());
    // WHY: Client.send honors Request.followRedirects — we need Location only.
    final streamed = await _http.send(req).timeout(const Duration(seconds: 30));
    final res = await http.Response.fromStream(streamed);
    if (res.statusCode == 401) {
      throw AsrApiException('연결하려면 먼저 로그인하세요.', 401);
    }
    if (res.statusCode == 503) {
      throw AsrApiException('카카오 연결이 꺼져 있습니다.', 503);
    }
    if (res.statusCode != 302 && res.statusCode != 301) {
      throw AsrApiException(
        '카카오 연결을 시작할 수 없습니다.',
        res.statusCode,
      );
    }
    final loc = (res.headers['location'] ?? '').trim();
    if (loc.isEmpty) {
      throw AsrApiException('카카오 연결 주소가 없습니다.', 502);
    }
    if (loc.startsWith('http://') || loc.startsWith('https://')) {
      return loc;
    }
    return _uri(loc).toString();
  }

  /// POST /api/auth/email/magic/request with intent=link (design/146a).
  Future<String> requestEmailLinkMagic({required String email}) async {
    final res = await _http
        .post(
          _uri('/api/auth/email/magic/request'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'email': email.trim(),
            'client': kMagicLinkClient,
            'intent': 'link',
          }),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'email/magic/request');
    if (map['ok'] != true) {
      throw AsrApiException(
        '${map['message'] ?? map['error'] ?? 'magic_request_failed'}',
        res.statusCode,
      );
    }
    return '${map['message'] ?? '연결 링크를 이메일로 보냈습니다.'}';
  }

  /// POST /api/auth/email/magic/request — SMTP send; no session yet (design/77).
  /// [kMagicLinkClient] ``web_app`` lands the opened link on /app/ (design/405).
  /// [client] ``android`` appends ``mobile=1`` so open deep-links the app (design/85).
  Future<String> requestMagicLink({required String email}) async {
    final res = await _http
        .post(
          _uri('/api/auth/email/magic/request'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'email': email.trim(),
            'client': kMagicLinkClient,
          }),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'email/magic/request');
    if (map['ok'] != true) {
      throw AsrApiException(
        '${map['message'] ?? map['error'] ?? 'magic_request_failed'}',
        res.statusCode,
      );
    }
    return '${map['message'] ?? '로그인 링크를 이메일로 보냈습니다.'}';
  }

  /// Absolute URL for Google Custom-Tab GIS start (mobile; design/65).
  String googleMobileStartUrl({String mode = 'login'}) {
    final m = mode.trim().isEmpty ? 'login' : mode.trim();
    return _uri('/api/auth/google/mobile/start').replace(
      queryParameters: {'mode': m},
    ).toString();
  }

  /// design/407 — web app: same-tab Google page that lands back on /app/.
  String googleWebStartUrl({String mode = 'login'}) {
    final m = mode.trim().isEmpty ? 'login' : mode.trim();
    return _uri('/api/auth/google/mobile/start').replace(
      queryParameters: {'mode': m, 'land': 'app'},
    ).toString();
  }

  /// design/407 — web app: same-tab Kakao start whose callback lands on /app/.
  String kakaoWebStartUrl({String mode = 'login'}) {
    final m = mode.trim().isEmpty ? 'login' : mode.trim();
    return _uri('/api/auth/kakao/start').replace(
      queryParameters: {'mode': m, 'land': 'app'},
    ).toString();
  }

  /// Absolute URL for Kakao Custom-Tab start (mobile=1).
  String kakaoStartUrl({String mode = 'login'}) {
    final m = mode.trim().isEmpty ? 'login' : mode.trim();
    return _uri('/api/auth/kakao/start').replace(
      queryParameters: {'mode': m, 'mobile': '1'},
    ).toString();
  }

  /// POST /api/auth/email/login — sets `asr_session` cookie on success.
  Future<AsrUser> loginEmail({
    required String email,
    required String password,
  }) async {
    final res = await _http
        .post(
          _uri('/api/auth/email/login'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'email': email.trim(),
            'password': password,
          }),
        )
        .timeout(const Duration(seconds: 30));
    await _captureSession(res);
    final map = _decodeObject(res, 'email/login');
    final userRaw = map['user'];
    final user = AsrUser.fromJson(
      userRaw is Map ? Map<String, dynamic>.from(userRaw) : null,
    );
    if (user.isEmpty) {
      throw AsrApiException('email/login returned empty user', res.statusCode);
    }
    return user;
  }

  /// POST /api/auth/email/register — same cookie capture as login.
  Future<AsrUser> registerEmail({
    required String email,
    required String password,
    String name = '',
  }) async {
    final res = await _http
        .post(
          _uri('/api/auth/email/register'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'email': email.trim(),
            'password': password,
            'name': name.trim(),
          }),
        )
        .timeout(const Duration(seconds: 30));
    await _captureSession(res);
    final map = _decodeObject(res, 'email/register');
    final userRaw = map['user'];
    final user = AsrUser.fromJson(
      userRaw is Map ? Map<String, dynamic>.from(userRaw) : null,
    );
    if (user.isEmpty) {
      throw AsrApiException('email/register returned empty user', res.statusCode);
    }
    return user;
  }


  /// GET /api/cache/papers — authenticated library listing.
  ///
  /// EDGE: non-list `papers` · null entries · missing id/title → skipped.
  /// design/174 — [fresh] bypasses API remote-index TTL after ingest.
  Future<List<PaperEntry>> listPapers({bool fresh = false}) async {
    final q = fresh ? '?fresh=1' : '';
    final res = await _http
        .get(_uri('/api/cache/papers$q'), headers: await _headers())
        .timeout(const Duration(seconds: 60));
    final map = _decodeObject(res, 'cache/papers');
    final raw = map['papers'];
    if (raw is! List) {
      // EDGE: ok:true but papers missing/wrong type → empty library
      return const [];
    }
    final out = <PaperEntry>[];
    for (final item in raw) {
      if (item is! Map) continue;
      final e = PaperEntry.fromJson(Map<String, dynamic>.from(item));
      if (e.isValid) out.add(e);
    }
    return out;
  }

  /// DELETE /api/cache/papers/{id} — local + GCS paper + user records (design/102+177).
  Future<void> deletePaper(String cacheId, {String? handoffId}) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final headers = await _headers();
    final hid = (handoffId ?? '').trim();
    if (hid.isNotEmpty) {
      headers['X-Asr-Handoff-Id'] = hid;
    }
    try {
      final res = await _http
          .delete(
            _uri('/api/cache/papers/${Uri.encodeComponent(id)}'),
            headers: headers,
          )
          .timeout(const Duration(seconds: 60));
      if (res.statusCode == 404) {
        throw AsrApiException('삭제할 보관본을 찾지 못했습니다.', 404);
      }
      final map = _decodeObject(res, 'cache/delete');
      if (map['ok'] == false) {
        throw AsrApiException(
          '${map['message'] ?? '삭제에 실패했습니다.'}',
          res.statusCode,
        );
      }
    } on TimeoutException catch (e) {
      // design/177 — make DELETE timeouts joinable (route=cache/delete).
      _breadcrumbTimeout('cache/delete', e);
      rethrow;
    }
  }

  /// POST /api/cache/papers/{id}/reanalyze — design/145 · design/20.
  Future<({String jobId, String cacheId})> startReanalyze(
    String cacheId, {
    bool translate = true,
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final q = translate ? '?translate=1' : '?translate=0';
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/reanalyze$q'),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 120));
    if (res.statusCode == 404) {
      throw AsrApiException(
        '원본 파일이 없어 재분석할 수 없습니다.',
        404,
      );
    }
    final map = _decodeObject(res, 'cache/reanalyze');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? '재분석을 시작하지 못했습니다.'}',
        res.statusCode,
      );
    }
    final jobId = '${map['job_id'] ?? ''}'.trim();
    final cid = '${map['cache_id'] ?? id}'.trim();
    if (jobId.isEmpty) {
      throw AsrApiException('작업 ID를 받지 못했습니다.', 500);
    }
    asrEvidenceBus?.adoptJobTrace('${map['trace_id'] ?? ''}');
    asrEvidenceBus?.record(
      'reanalyze_start',
      severity: 'lifecycle',
      stage: 'ok',
      jobId: jobId,
      cacheId: cid,
      ok: true,
      details: {'want_translate_sent': translate},
    );
    return (jobId: jobId, cacheId: cid);
  }

  /// POST /api/cache/papers/{id}/merge-supplementary — design/152.
  Future<Map<String, dynamic>> mergeSupplementary(String mainCacheId) async {
    final id = mainCacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final res = await _http
        .post(
          _uri(
            '/api/cache/papers/${Uri.encodeComponent(id)}/merge-supplementary',
          ),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 120));
    final map = _decodeObject(res, 'cache/merge-supplementary');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? '보충자료 합치기에 실패했습니다.'}',
        res.statusCode,
      );
    }
    return map;
  }

  /// POST /api/cache/papers/{id}/attach — design/492. Parts already inside the
  /// paper are skipped by the server.
  Future<Map<String, dynamic>> attachParts(
    String mainCacheId,
    List<({String id, String section})> parts,
  ) async {
    final id = mainCacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/attach'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'parts': [
              for (final p in parts) {'id': p.id, 'section': p.section},
            ],
          }),
        )
        .timeout(const Duration(seconds: 180));
    final map = _decodeObject(res, 'cache/attach');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? '문서 합치기에 실패했습니다.'}',
        res.statusCode,
      );
    }
    return map;
  }

  /// GET /api/cache/papers/{id}/headings — design/470. `[]` when the server keeps
  /// none for this paper; null when it could not be asked.
  Future<List<Map<String, String>>?> fetchPaperHeadings(String cacheId) async {
    final id = cacheId.trim();
    if (id.isEmpty) return null;
    try {
      final res = await _http
          .get(
            _uri('/api/cache/papers/${Uri.encodeComponent(id)}/headings'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 30));
      if (res.statusCode == 400 || res.statusCode == 404) return const [];
      if (res.statusCode < 200 || res.statusCode >= 300) return null;
      final raw = jsonDecode(utf8.decode(res.bodyBytes));
      final list = raw is Map ? raw['headings'] : null;
      if (list is! List) return const [];
      return [
        for (final row in list)
          if (row is Map)
            {'text': '${row['text'] ?? ''}', 'from': '${row['from'] ?? ''}'},
      ];
    } catch (_) {
      return null;
    }
  }

  /// GET /api/cache/papers/{id}/layout_map — design/151 overlay boxes.
  Future<Map<String, dynamic>> fetchLayoutMap(String cacheId) async {
    final id = cacheId.trim();
    final res = await _http
        .get(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/layout_map'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    final map = _decodeObject(res, 'cache/layout_map');
    if (map['ok'] == false) {
      throw AsrApiException('${map['message'] ?? 'layout_map failed'}', res.statusCode);
    }
    return Map<String, dynamic>.from(map['layout_map'] as Map? ?? {});
  }

  /// GET /api/cache/papers/{id}/slot_plan — design/151 slot carousel plan.
  Future<Map<String, dynamic>> fetchSlotPlan(String cacheId) async {
    final id = cacheId.trim();
    final res = await _http
        .get(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/slot_plan'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    final map = _decodeObject(res, 'cache/slot_plan');
    if (map['ok'] == false) {
      throw AsrApiException('${map['message'] ?? 'slot_plan failed'}', res.statusCode);
    }
    return Map<String, dynamic>.from(map['slot_plan'] as Map? ?? {});
  }

  /// POST assign body/caption box to slot — design/151 overlay editor.
  Future<void> assignSlot(
    String cacheId,
    String slotKey, {
    String? bodyBoxId,
    String? captionBoxId,
    String? captionText,
  }) async {
    final id = cacheId.trim();
    final sk = Uri.encodeComponent(slotKey.trim());
    final body = <String, dynamic>{};
    if (bodyBoxId != null && bodyBoxId.trim().isNotEmpty) {
      body['body_box_id'] = bodyBoxId.trim();
    }
    if (captionBoxId != null && captionBoxId.trim().isNotEmpty) {
      body['caption_box_id'] = captionBoxId.trim();
    }
    if (captionText != null && captionText.trim().isNotEmpty) {
      body['caption_text'] = captionText.trim();
    }
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/slots/$sk/assign'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 90));
    final map = _decodeObject(res, 'cache/slot/assign');
    if (map['ok'] == false) {
      throw AsrApiException('${map['message'] ?? 'assign failed'}', res.statusCode);
    }
  }

  /// POST re-render slot PNG after assign — design/151.
  Future<void> renderSlot(String cacheId, String slotKey) async {
    final id = cacheId.trim();
    final sk = Uri.encodeComponent(slotKey.trim());
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/slots/$sk/render'),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 120));
    final map = _decodeObject(res, 'cache/slot/render');
    if (map['ok'] == false) {
      throw AsrApiException('${map['message'] ?? 'render failed'}', res.statusCode);
    }
  }

  /// HEAD /api/cache/papers/{id}/source — design/163-E.
  Future<({String contentHash, int contentLength, String filename})?>
      headPaperSource(String cacheId) async {
    final id = cacheId.trim();
    final res = await _http
        .head(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/source'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    if (res.statusCode == 404) return null;
    if (res.statusCode == 413) {
      throw AsrApiException('원본이 너무 큽니다.', 413);
    }
    if (res.statusCode != 200) {
      throw AsrApiException('원본 정보를 가져오지 못했습니다.', res.statusCode);
    }
    final hash = res.headers['x-content-hash'] ?? '';
    final len = int.tryParse(res.headers['content-length'] ?? '') ?? 0;
    final name = res.headers['x-source-filename'] ?? 'source.pdf';
    return (contentHash: hash, contentLength: len, filename: name);
  }

  /// GET /api/cache/papers/{id}/source — design/163-E.
  Future<Uint8List> fetchPaperSourceBytes(String cacheId) async {
    final id = cacheId.trim();
    final res = await _http
        .get(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/source'),
          headers: await _headers(),
        )
        .timeout(const Duration(minutes: 3));
    if (res.statusCode == 404) {
      throw AsrApiException('원본이 없습니다.', 404);
    }
    if (res.statusCode == 413) {
      throw AsrApiException('원본이 너무 큽니다.', 413);
    }
    if (res.statusCode != 200) {
      throw AsrApiException('원본을 받지 못했습니다.', res.statusCode);
    }
    if (res.bodyBytes.isEmpty) {
      throw AsrApiException('원본이 비어 있습니다.', 500);
    }
    return res.bodyBytes;
  }

  /// GET /api/cache/papers/{id}/page_preview?page_index=N — design/163.
  Future<Uint8List> fetchPagePreview(String cacheId, int pageIndex) async {
    final id = cacheId.trim();
    final res = await _http
        .get(
          _uri(
            '/api/cache/papers/${Uri.encodeComponent(id)}/page_preview'
            '?page_index=$pageIndex',
          ),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 90));
    if (res.statusCode == 404) {
      throw AsrApiException('페이지 미리보기를 받지 못했습니다.', 404);
    }
    if (res.statusCode != 200) {
      throw AsrApiException('페이지 미리보기 실패', res.statusCode);
    }
    if (res.bodyBytes.isEmpty) {
      throw AsrApiException('빈 페이지 이미지', 500);
    }
    return res.bodyBytes;
  }

  /// Import title switch. Called only after the user flips an empty side.
  Future<({bool ok, String title})> verifyImportTitle({
    required Uint8List bytes,
    required String filename,
  }) async {
    final req = http.MultipartRequest('POST', _uri('/api/import/title-verify'));
    req.headers.addAll(await _headers());
    final name = filename.trim().isEmpty ? 'paper.pdf' : filename.trim();
    final lower = name.toLowerCase();
    final type = lower.endsWith('.docx')
        ? MediaType(
            'application',
            'vnd.openxmlformats-officedocument.wordprocessingml.document',
          )
        : MediaType('application', 'pdf');
    req.files.add(
      http.MultipartFile.fromBytes('file', bytes, filename: name, contentType: type),
    );
    final sent = await req.send().timeout(const Duration(seconds: 120));
    final res = await http.Response.fromStream(sent);
    if (res.statusCode == 401 || res.statusCode == 403) {
      throw AsrApiException('로그인 후 제목을 다시 확인할 수 있습니다.', res.statusCode);
    }
    Map<String, dynamic> body = {};
    try {
      final decoded = jsonDecode(res.body);
      if (decoded is Map) body = Map<String, dynamic>.from(decoded);
    } catch (_) {}
    final title = '${body['title'] ?? ''}'.trim();
    if (res.statusCode == 200 && body['ok'] == true && title.isNotEmpty) {
      return (ok: true, title: title);
    }
    return (ok: false, title: '');
  }

  /// POST multipart figure_edit commit — design/163.
  Future<void> commitFigureEdit({
    required String cacheId,
    required Map<String, dynamic> layoutMap,
    required Map<String, dynamic> slotPlan,
    required List<({
      String slotKey,
      String caption,
      int? pageIndex,
      Uint8List png,
    })> figures,
  }) async {
    final id = cacheId.trim();
    final manifest = {
      'layout_map': layoutMap,
      'slot_plan': slotPlan,
      'figures': [
        for (var i = 0; i < figures.length; i++)
          {
            'slot_key': figures[i].slotKey,
            'caption': figures[i].caption,
            'page_index': figures[i].pageIndex,
            'file_field': 'slot_$i',
          },
      ],
    };
    final req = http.MultipartRequest(
      'POST',
      _uri('/api/cache/papers/${Uri.encodeComponent(id)}/figure_edit/commit'),
    );
    final headers = await _headers();
    headers.remove('Content-Type');
    req.headers.addAll(headers);
    req.fields['manifest'] = jsonEncode(manifest);
    for (var i = 0; i < figures.length; i++) {
      req.files.add(
        http.MultipartFile.fromBytes(
          'slot_$i',
          figures[i].png,
          filename: '${figures[i].slotKey.replaceAll(':', '_')}.png',
        ),
      );
    }
    final streamed = await req.send().timeout(const Duration(minutes: 3));
    final res = await http.Response.fromStream(streamed);
    final map = _decodeObject(res, 'figure_edit/commit');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? 'commit failed'}',
        res.statusCode,
      );
    }
  }

  static final _pdfNameRe = RegExp(r'\.pdf$', caseSensitive: false);
  static final _docxNameRe = RegExp(r'\.docx$', caseSensitive: false);

  /// POST /api/ingest (multipart `file`) then poll `/api/ingest/jobs/{id}`.
  ///
  /// design/249 — PDF (`%PDF`) or DOCX (ZIP `PK`).
  void _validatePdfBytes(String filename, Uint8List bytes) {
    _validateIngestBytes(filename, bytes);
  }

  void _validateIngestBytes(String filename, Uint8List bytes) {
    final name = filename.trim();
    if (name.isEmpty) {
      throw AsrApiException('파일 이름이 비어 있습니다.', 400);
    }
    final isPdf = _pdfNameRe.hasMatch(name);
    final isDocx = _docxNameRe.hasMatch(name);
    if (!isPdf && !isDocx) {
      throw AsrApiException('PDF 또는 Word(.docx)만 업로드할 수 있습니다.', 400);
    }
    if (bytes.isEmpty) {
      throw AsrApiException('빈 파일입니다.', 400);
    }
    if (bytes.length > kMaxUploadBytes) {
      throw AsrApiException('파일이 너무 큽니다 (최대 100MB).', 413);
    }
    if (isPdf) {
      if (bytes.length < 5 ||
          bytes[0] != 0x25 ||
          bytes[1] != 0x50 ||
          bytes[2] != 0x44 ||
          bytes[3] != 0x46) {
        throw AsrApiException('유효한 PDF가 아닙니다.', 400);
      }
      return;
    }
    // docx = ZIP (PK)
    if (bytes.length < 4 || bytes[0] != 0x50 || bytes[1] != 0x4b) {
      throw AsrApiException('유효한 Word(.docx)가 아닙니다.', 400);
    }
  }

  /// design/72 — create chunked upload session for [contentHash]/[size].
  Future<({String uploadId, int chunkSize, int receivedOffset, String prefixSha256})>
      createChunkedUpload({
    required String filename,
    required String contentHash,
    required int size,
  }) async {
    // design/463 — the web session is an HttpOnly cookie the app cannot read;
    // the server decides (401) there.
    if (!kIsWeb && !await _hasSessionToken()) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }
    final res = await _http
        .post(
          _uri('/api/ingest/uploads'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'filename': filename.trim(),
            'content_hash': contentHash.trim().toLowerCase(),
            'size': size,
          }),
        )
        .timeout(const Duration(seconds: 60));
    await _captureSession(res);
    final map = _decodeObject(res, 'ingest/uploads');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? '업로드 세션 실패'}',
        res.statusCode,
      );
    }
    final uploadId = '${map['upload_id'] ?? ''}'.trim();
    if (!RegExp(r'^upl_[a-f0-9]{12}$').hasMatch(uploadId)) {
      throw AsrApiException('업로드 ID를 받지 못했습니다.', 500);
    }
    final chunkSize =
        map['chunk_size'] is num ? (map['chunk_size'] as num).toInt() : 262144;
    final offset = map['received_offset'] is num
        ? (map['received_offset'] as num).toInt()
        : 0;
    return (
      uploadId: uploadId,
      chunkSize: chunkSize > 0 ? chunkSize : 262144,
      receivedOffset: offset < 0 ? 0 : offset,
      prefixSha256: '${map['prefix_sha256'] ?? ''}'.trim().toLowerCase(),
    );
  }

  /// GET upload session for integrity probe before resume.
  Future<
      ({
        int receivedOffset,
        String prefixSha256,
        String contentHash,
        int size,
        int chunkSize,
      })> getChunkedUpload(String uploadId) async {
    final id = uploadId.trim();
    if (!RegExp(r'^upl_[a-f0-9]{12}$').hasMatch(id)) {
      throw AsrApiException('잘못된 업로드 ID입니다.', 400);
    }
    final res = await _http
        .get(
          _uri('/api/ingest/uploads/${Uri.encodeComponent(id)}'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    if (res.statusCode == 404) {
      throw AsrApiException('업로드 세션을 찾을 수 없습니다.', 404);
    }
    final map = _decodeObject(res, 'ingest/uploads/get');
    final cs =
        map['chunk_size'] is num ? (map['chunk_size'] as num).toInt() : 262144;
    return (
      receivedOffset: map['received_offset'] is num
          ? (map['received_offset'] as num).toInt()
          : 0,
      prefixSha256: '${map['prefix_sha256'] ?? ''}'.trim().toLowerCase(),
      contentHash: '${map['content_hash'] ?? ''}'.trim().toLowerCase(),
      size: map['size'] is num ? (map['size'] as num).toInt() : 0,
      chunkSize: cs > 0 ? cs : 262144,
    );
  }

  /// PUT one contiguous chunk at [offset].
  Future<int> putChunkedUpload({
    required String uploadId,
    required int offset,
    required Uint8List chunk,
    required String chunkSha256,
  }) async {
    final id = uploadId.trim();
    final res = await _http
        .put(
          _uri('/api/ingest/uploads/${Uri.encodeComponent(id)}')
              .replace(queryParameters: {'offset': '$offset'}),
          headers: {
            ...await _headers(),
            'Content-Type': 'application/octet-stream',
            'X-Chunk-Sha256': chunkSha256,
          },
          body: chunk,
        )
        .timeout(const Duration(seconds: 60));
    if (res.statusCode == 429) {
      // design/73 — surface server copy; never pretend chunk succeeded.
      throw AsrApiException('요청이 너무 많습니다.', 429);
    }
    if (res.statusCode == 409 || res.statusCode == 400) {
      var msg = '조각 무결성 검사에 실패했습니다. 다시 올려 주세요.';
      try {
        final body = jsonDecode(res.body);
        if (body is Map) {
          final code = '${body['error'] ?? ''}'.trim();
          final serverMsg = '${body['message'] ?? ''}'.trim();
          if (code == 'offset_mismatch') {
            msg = '업로드 조각 순서가 어긋났습니다. 다시 올려 주세요.';
          } else if (code == 'chunk_hash_mismatch') {
            msg = '업로드 조각 해시가 맞지 않습니다. 다시 올려 주세요.';
          } else if (serverMsg.isNotEmpty) {
            msg = serverMsg;
          }
        }
      } catch (_) {}
      throw AsrApiException(msg, res.statusCode);
    }
    final map = _decodeObject(res, 'ingest/uploads/put');
    return map['received_offset'] is num
        ? (map['received_offset'] as num).toInt()
        : offset + chunk.length;
  }

  /// Assemble + start ingest job from a completed chunk session.
  Future<({String jobId, String contentHash, bool queued})>
      completeChunkedUpload(
    String uploadId, {
    bool shadowingPractice = false,
    bool translate = true,
    bool queue = false,
    bool adoptTrace = true,
  }) async {
    final id = uploadId.trim();
    final q = _ingestOptQuery(
      shadowingPractice: shadowingPractice,
      translate: translate,
      queue: queue,
    );
    final res = await _http
        .post(
          _uri('/api/ingest/uploads/${Uri.encodeComponent(id)}/complete$q'),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 120));
    final map = _decodeObject(res, 'ingest/uploads/complete');
    if (map['ok'] == false) {
      throw AsrApiException(
        '${map['message'] ?? '업로드 완료 처리 실패'}',
        res.statusCode,
      );
    }
    final jobId = '${map['job_id'] ?? ''}'.trim();
    if (jobId.isEmpty) {
      throw AsrApiException('작업 ID를 받지 못했습니다.', 500);
    }
    if (adoptTrace) {
      asrEvidenceBus?.adoptJobTrace('${map['trace_id'] ?? ''}');
    }
    return (
      jobId: jobId,
      contentHash: '${map['content_hash'] ?? ''}'.trim().toLowerCase(),
      queued: map['queued'] == true,
    );
  }

  /// design/72 — all PDFs: chunked put → complete → returns job_id.
  ///
  /// [existingUploadId]: resume after integrity check (caller verified prefix).
  Future<({String jobId, String contentHash, String uploadId, bool queued})>
      startIngestPdfBytesChunked({
    required String filename,
    required Uint8List bytes,
    required String contentHash,
    String? existingUploadId,
    void Function(int percent, String message)? onProgress,
    Future<void> Function(String uploadId)? onUploadId,
    bool shadowingPractice = false,
    bool translate = true,
    bool Function()? isCancelled,
    bool queue = false,
    bool adoptTrace = true,
  }) async {
    _validatePdfBytes(filename, bytes);
    // design/463 — the web session is an HttpOnly cookie the app cannot read;
    // the server decides (401) there.
    if (!kIsWeb && !await _hasSessionToken()) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }

    var uploadId = (existingUploadId ?? '').trim();
    var offset = 0;
    var chunkSize = 262144;
    if (uploadId.isNotEmpty) {
      final st = await getChunkedUpload(uploadId);
      // EDGE: server session must match this file — else caller should have wiped.
      if (st.contentHash != contentHash.toLowerCase() || st.size != bytes.length) {
        throw AsrApiException('업로드 세션이 파일과 맞지 않습니다.', 409);
      }
      offset = st.receivedOffset;
      chunkSize = st.chunkSize;
      if (offset > 0) {
        final prefix = bytes.sublist(0, offset);
        final localPrefix = sha256Hex(prefix);
        if (localPrefix != st.prefixSha256) {
          // WHY (product): resume only after prior chunk integrity OK.
          throw AsrApiException('이전 조각 무결성 검사에 실패했습니다.', 409);
        }
      }
      if (onUploadId != null) await onUploadId(uploadId);
    } else {
      final created = await createChunkedUpload(
        filename: filename,
        contentHash: contentHash,
        size: bytes.length,
      );
      uploadId = created.uploadId;
      chunkSize = created.chunkSize;
      offset = created.receivedOffset;
      // WHY: persist upload_id before first PUT so kill mid-transfer can resume.
      if (onUploadId != null) await onUploadId(uploadId);
    }

    while (offset < bytes.length) {
      // design/132 — abort mid-chunk loop when user cancels.
      if (isCancelled?.call() == true) {
        throw UploadCancelledException();
      }
      final end = (offset + chunkSize > bytes.length)
          ? bytes.length
          : offset + chunkSize;
      final chunk = bytes.sublist(offset, end);
      final chunkHash = sha256Hex(chunk);
      offset = await putChunkedUpload(
        uploadId: uploadId,
        offset: offset,
        chunk: chunk,
        chunkSha256: chunkHash,
      );
      final pct = ((offset * 40) / bytes.length).floor().clamp(0, 40);
      onProgress?.call(pct, '조각 올리는 중');
    }

    if (isCancelled?.call() == true) {
      throw UploadCancelledException();
    }
    onProgress?.call(45, '조각 조립 · 처리 시작');
    final done = await completeChunkedUpload(
      uploadId,
      shadowingPractice: shadowingPractice,
      translate: translate,
      queue: queue,
      adoptTrace: adoptTrace,
    );
    return (
      jobId: done.jobId,
      contentHash: done.contentHash.isEmpty ? contentHash : done.contentHash,
      uploadId: uploadId,
      queued: done.queued,
    );
  }

  static String sha256Hex(List<int> bytes) =>
      sha256.convert(bytes).toString();

  /// Legacy multipart start (web-compat / kill-switch fallback).
  Future<({String jobId, String contentHash})> startIngestPdfBytes({
    required String filename,
    required Uint8List bytes,
    bool shadowingPractice = false,
    bool translate = true,
  }) async {
    _validatePdfBytes(filename, bytes);

    // design/463 — the web session is an HttpOnly cookie the app cannot read;
    // the server decides (401) there.
    if (!kIsWeb && !await _hasSessionToken()) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }

    final ingestPath =
        '/api/ingest${_ingestOptQuery(shadowingPractice: shadowingPractice, translate: translate)}';
    final req = http.MultipartRequest('POST', _uri(ingestPath));
    req.headers.addAll(await _headers());
    req.headers['Accept'] = 'application/json';
    req.files.add(
      http.MultipartFile.fromBytes('file', bytes, filename: filename.trim()),
    );

    final streamed =
        await _http.send(req).timeout(const Duration(minutes: 3));
    final startRes = await http.Response.fromStream(streamed);
    await _captureSession(startRes);
    final start = _decodeObject(startRes, 'ingest');
    if (start['ok'] == false) {
      throw AsrApiException(
        '${start['message'] ?? '업로드에 실패했습니다.'}',
        startRes.statusCode,
      );
    }
    final jobId = '${start['job_id'] ?? ''}'.trim();
    if (jobId.isEmpty) {
      throw AsrApiException('작업 ID를 받지 못했습니다.', 500);
    }
    asrEvidenceBus?.adoptJobTrace('${start['trace_id'] ?? ''}');
    final hash = '${start['content_hash'] ?? ''}'.trim().toLowerCase();
    return (jobId: jobId, contentHash: hash);
  }

  /// design/487 - one look at an ingest job; null when the server cannot say.
  Future<Map<String, dynamic>?> peekIngestJob(String jobId) async {
    final jid = jobId.trim();
    if (jid.isEmpty) return null;
    try {
      final res = await _http
          .get(
            _uri('/api/ingest/jobs/${Uri.encodeComponent(jid)}'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 20));
      if (res.statusCode < 200 || res.statusCode >= 300) return null;
      final decoded = jsonDecode(res.body);
      return decoded is Map ? Map<String, dynamic>.from(decoded) : null;
    } catch (_) {
      return null;
    }
  }

  /// Poll `/api/ingest/jobs/{id}` until done (design/71 reattach).
  ///
  /// design/158 — [idleTimeout] resets on each server percent/message change;
  /// [maxDuration] is an absolute safety cap (replaces fixed 20m wall clock).

  void _emitIngestPollTerminal({
    required String jobId,
    required String outcome,
    int? percent,
    int? httpStatus,
    bool hasCacheId = false,
    bool willRefreshLibrary = false,
    String? message,
    int? bodyBytes,
  }) {
    asrEvidenceBus?.record(
      'ingest_poll_terminal',
      severity: outcome == 'ok' ? 'lifecycle' : 'error',
      jobId: jobId,
      route: 'ingest/jobs/poll',
      httpStatus: httpStatus,
      percent: percent,
      ok: outcome == 'ok',
      code: outcome,
      message: message == null
          ? ''
          : (message.length > 200 ? message.substring(0, 200) : message),
      details: {
        'outcome': outcome,
        'has_cache_id': hasCacheId ? 1 : 0,
        'will_refresh_library': willRefreshLibrary ? 1 : 0,
        if (bodyBytes != null) 'body_bytes': bodyBytes,
      },
    );
  }

  Future<IngestJobResult> pollIngestJob({
    required String jobId,
    void Function(int percent, String message)? onProgress,
    Duration pollInterval = const Duration(milliseconds: 500),
    Duration idleTimeout = const Duration(minutes: 5),
    Duration maxDuration = const Duration(hours: 2),
    bool Function()? isCancelled,
    void Function(int? ahead)? onWaiting,
  }) async {
    final jid = jobId.trim();
    if (jid.isEmpty || !RegExp(r'^job_[a-f0-9]{12}$').hasMatch(jid)) {
      throw AsrApiException('잘못된 작업 ID입니다.', 400);
    }
    var absoluteDeadline = DateTime.now().add(maxDuration);
    var idleDeadline = DateTime.now().add(idleTimeout);
    var lastPct = -1;
    var lastMsg = '';
    var parkedOnce = false;
    while (DateTime.now().isBefore(absoluteDeadline)) {
      if (DateTime.now().isAfter(idleDeadline)) {
        _breadcrumbApiFail(
          'ingest/jobs/poll',
          504,
          '분석 진행이 멈춘 것 같습니다. 아래 「이어서 분석하기」를 눌러 주세요.',
        );
        _emitIngestPollTerminal(
          jobId: jid,
          outcome: 'idle_timeout',
          httpStatus: 504,
          willRefreshLibrary: true,
          message: '분석 진행이 멈춘 것 같습니다. 아래 「이어서 분석하기」를 눌러 주세요.',
        );
        throw AsrApiException(
          '분석 진행이 멈춘 것 같습니다. 아래 「이어서 분석하기」를 눌러 주세요.',
          504,
        );
      }
      // design/132 — stop polling after user cancel (server wipe → 404 is OK).
      if (isCancelled?.call() == true) {
        _emitIngestPollTerminal(jobId: jid, outcome: 'cancelled');
        throw UploadCancelledException();
      }
      // design/396 — off screen, ask once a minute; after 30 minutes, wait.
      final parked = await pollPause(pollInterval);
      if (parked > Duration.zero) {
        absoluteDeadline = absoluteDeadline.add(parked);
        idleDeadline = DateTime.now().add(idleTimeout);
        if (!parkedOnce) {
          parkedOnce = true;
          asrEvidenceBus?.record(
            'ingest_poll_tick',
            severity: 'lifecycle',
            jobId: jid,
            percent: lastPct < 0 ? 0 : lastPct,
            stage: 'poll_parked',
            details: {'parked_s': parked.inSeconds},
          );
        }
      }
      if (isCancelled?.call() == true) {
        throw UploadCancelledException();
      }
      final stRes = await _http
          .get(
            _uri('/api/ingest/jobs/${Uri.encodeComponent(jid)}'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 60));
      if (stRes.statusCode == 401) {
        _breadcrumbApiFail('ingest/jobs', 401, '로그인이 필요합니다.');
        throw AsrApiException('로그인이 필요합니다.', 401);
      }
      if (stRes.statusCode == 404) {
        // EDGE: after cancel wipe, 404 is expected — treat as cancelled if flagged.
        if (isCancelled?.call() == true) {
          throw UploadCancelledException();
        }
        // EDGE: job lost even after GCS — fail-closed, no fake success.
        _breadcrumbApiFail('ingest/jobs', 404, '작업을 찾을 수 없습니다.');
        _emitIngestPollTerminal(
          jobId: jid,
          outcome: 'http_error',
          httpStatus: 404,
          willRefreshLibrary: true,
          bodyBytes: stRes.bodyBytes.length,
        );
        throw AsrApiException('작업을 찾을 수 없습니다. 다시 시도해 주세요.', 404);
      }
      if (stRes.statusCode < 200 || stRes.statusCode >= 300) {
        _breadcrumbApiFail('ingest/jobs', stRes.statusCode, '진행 상태 조회 실패');
        _emitIngestPollTerminal(
          jobId: jid,
          outcome: 'http_error',
          httpStatus: stRes.statusCode,
          willRefreshLibrary: true,
          bodyBytes: stRes.bodyBytes.length,
        );
        throw AsrApiException('진행 상태 조회 실패', stRes.statusCode);
      }
      final decoded = jsonDecode(stRes.body);
      if (decoded is! Map) {
        _breadcrumbApiFail('ingest/jobs', 500, '진행 상태 형식이 올바르지 않습니다.');
        throw AsrApiException('진행 상태 형식이 올바르지 않습니다.', 500);
      }
      final st = Map<String, dynamic>.from(decoded);
      // design/493 — waiting its turn on the server is alive, not idle.
      if (st['queue_waiting'] == true) {
        idleDeadline = DateTime.now().add(idleTimeout);
        onWaiting?.call(
          st['queue_ahead'] is num ? (st['queue_ahead'] as num).toInt() : null,
        );
      }
      final pct = st['percent'] is num ? (st['percent'] as num).toInt() : 0;
      final msg = '${st['message'] ?? ''}'.trim();
      final cacheId = '${st['cache_id'] ?? st['result_cache_id'] ?? ''}'.trim();
      // design/169g phase 5 — join mobile evidence to server job trace
      asrEvidenceBus?.adoptJobTrace('${st['trace_id'] ?? ''}');
      if (pct != lastPct || msg != lastMsg) {
        lastPct = pct;
        lastMsg = msg;
        idleDeadline = DateTime.now().add(idleTimeout);
        asrEvidenceBus?.record(
          'ingest_poll_tick',
          severity: 'lifecycle',
          jobId: jid,
          percent: pct,
          stage: msg.isEmpty ? 'poll' : (msg.length > 40 ? msg.substring(0, 40) : msg),
        );
        // design/169g phase 3 — UI clock for join with server handoff/call_*
        asrEvidenceBus?.record(
          'progress_view',
          severity: 'sample',
          jobId: jid,
          cacheId: cacheId,
          percent: pct,
          stage: 'poll',
          details: {
            'view_side': 'mobile',
            'msg_hash': _progressMsgHash(msg),
            'msg_len': msg.length.clamp(0, 1000000),
            if (st['done'] == true) 'job_done': true,
          },
        );
      }
      onProgress?.call(pct, msg);

      final done = st['done'] == true;
      if (!done) continue;

      // EDGE: failed job may still be HTTP 200 with ok:false.
      // design/109: 422 = terminal (clear resume draft); not 5xx/retryable poll blip.
      final sessionId = '${st['session_id'] ?? ''}'.trim();
      if (st['ok'] == false && sessionId.isEmpty) {
        final errCode = '${st['error'] ?? ''}'.trim();
        final detail = msg.isNotEmpty
            ? msg
            : (errCode.isNotEmpty && errCode != 'ingest_failed'
                ? errCode
                : '처리에 실패했습니다.');
        asrEvidenceBus?.record(
          'client_api_fail',
          severity: 'error',
          route: 'ingest/jobs/terminal',
          jobId: jid,
          httpStatus: 422,
          message: detail.length > 200 ? detail.substring(0, 200) : detail,
          ok: false,
          code: 'ingest_failed',
          percent: pct,
        );
        _emitIngestPollTerminal(
          jobId: jid,
          outcome: 'job_error',
          percent: pct,
          httpStatus: 422,
          willRefreshLibrary: true,
          message: detail,
        );
        throw AsrApiException(
          detail,
          422,
        );
      }
      // WHY: library list is GCS/cache-backed — session_id alone is not durable.
      // EDGE: short-title skip finishes without cache_id — must not look like success.
      // design/108: avoid「보관 저장 실패: 완료」when server used bare「완료」.
      // cacheId already parsed above for progress_view each tick.
      if (cacheId.isEmpty) {
        final bareDone = msg.isEmpty || msg == '완료';
        final detail = bareDone
            ? '처리는 끝났지만 보관함에 저장되지 않았습니다. 제목이 너무 짧은 PDF일 수 있습니다.'
            : (msg.startsWith('보관') || msg.contains('보관함')
                ? msg
                : '보관 저장 실패: $msg');
        asrEvidenceBus?.record(
          'client_api_fail',
          severity: 'error',
          route: 'ingest/jobs/no_cache',
          jobId: jid,
          httpStatus: 422,
          message: detail.length > 200 ? detail.substring(0, 200) : detail,
          ok: false,
        );
        _emitIngestPollTerminal(
          jobId: jid,
          outcome: 'no_cache',
          percent: pct,
          httpStatus: 422,
          willRefreshLibrary: true,
          message: detail,
        );
        throw AsrApiException(
          detail,
          422,
        );
      }
      int asInt(Object? v) {
        if (v is int) return v;
        if (v is num) return v.toInt();
        return int.tryParse('$v') ?? 0;
      }

      _emitIngestPollTerminal(
        jobId: jid,
        outcome: 'ok',
        percent: pct > 0 ? pct : 100,
        hasCacheId: true,
        willRefreshLibrary: true,
        bodyBytes: stRes.bodyBytes.length,
      );
      return IngestJobResult(
        jobId: jid,
        cacheId: cacheId,
        sessionId: sessionId,
        title: '${st['title'] ?? ''}'.trim(),
        percent: pct > 0 ? pct : 100,
        contentHash: '${st['content_hash'] ?? ''}'.trim().toLowerCase(),
        harmonizePending: st['harmonize_pending'] == true,
        harmonizeTotal: asInt(st['harmonize_total']),
        harmonizeDone: asInt(st['harmonize_done']),
        harmonizeFailed: asInt(st['harmonize_failed']),
        harmonizeAttemptN: asInt(st['harmonize_attempt_n']),
      );
    }
    _breadcrumbApiFail(
      'ingest/jobs/poll',
      504,
      '전체 처리 시간이 너무 깁니다.',
    );
        _emitIngestPollTerminal(
      jobId: jid,
      outcome: 'absolute_timeout',
      httpStatus: 504,
      willRefreshLibrary: true,
    );
throw AsrApiException(
      '전체 처리 시간이 너무 깁니다. 잠시 후 「이어서 분석하기」를 눌러 주세요.',
      504,
    );
  }

  /// Full ingest: chunked upload + poll (design/72). Falls back to multipart
  /// only when chunked create returns 503 (kill switch).
  Future<IngestJobResult> ingestPdfBytes({
    required String filename,
    required Uint8List bytes,
    void Function(int percent, String message)? onProgress,
    Duration pollInterval = const Duration(milliseconds: 500),
    Duration idleTimeout = const Duration(minutes: 5),
    Duration maxDuration = const Duration(hours: 2),
    String? existingUploadId,
    bool shadowingPractice = false,
    bool translate = true,
  }) async {
    _validatePdfBytes(filename, bytes);
    final hash = sha256Hex(bytes);
    late final String jobId;
    late final String contentHash;
    try {
      final started = await startIngestPdfBytesChunked(
        filename: filename,
        bytes: bytes,
        contentHash: hash,
        existingUploadId: existingUploadId,
        onProgress: onProgress,
        shadowingPractice: shadowingPractice,
        translate: translate,
      );
      jobId = started.jobId;
      contentHash = started.contentHash;
    } on AsrApiException catch (e) {
      // Kill switch / older server — multipart path.
      if (e.statusCode == 503) {
        final started =
            await startIngestPdfBytes(
          filename: filename,
          bytes: bytes,
          shadowingPractice: shadowingPractice,
          translate: translate,
        );
        jobId = started.jobId;
        contentHash = started.contentHash;
        onProgress?.call(1, '업로드 완료, 처리 중');
      } else {
        rethrow;
      }
    }
    onProgress?.call(50, '처리 중');
    final result = await pollIngestJob(
      jobId: jobId,
      onProgress: (pct, msg) {
        // Map server 0–100 into remaining half of bar after chunk phase.
        final mapped = 50 + (pct.clamp(0, 100) ~/ 2);
        onProgress?.call(mapped, msg);
      },
      pollInterval: pollInterval,
      idleTimeout: idleTimeout,
      maxDuration: maxDuration,
    );
    if (result.contentHash.isEmpty && contentHash.isNotEmpty) {
      return IngestJobResult(
        jobId: result.jobId,
        cacheId: result.cacheId,
        sessionId: result.sessionId,
        title: result.title,
        percent: result.percent,
        contentHash: contentHash,
        harmonizePending: result.harmonizePending,
        harmonizeTotal: result.harmonizeTotal,
        harmonizeDone: result.harmonizeDone,
        harmonizeFailed: result.harmonizeFailed,
        harmonizeAttemptN: result.harmonizeAttemptN,
      );
    }
    return result;
  }




  /// design/188 — Google batch EN→KO for device-local residual fill.
  Future<List<String>> translateBatchEnToKo(List<String> texts) async {
    final res = await _http
        .post(
          _uri('/api/translate/batch'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'texts': texts}),
        )
        .timeout(const Duration(minutes: 3));
    if (res.statusCode == 401) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }
    final map = _decodeObject(res, 'translate/batch');
    if (map['ok'] != true) {
      throw AsrApiException(
        '${map['message'] ?? map['error'] ?? '번역 배치 실패'}',
        res.statusCode,
      );
    }
    final raw = map['ko'];
    if (raw is! List) return const [];
    return [for (final x in raw) '${x ?? ''}'];
  }

  /// design/185 — GET handoff manifest (sha256 map).
  Future<Map<String, dynamic>> getHandoffManifest(String cacheId) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final res = await _http
        .get(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/handoff-manifest'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    return _decodeObject(res, 'handoff-manifest');
  }

  /// design/185 — GET one handoff artifact bytes.
  Future<Uint8List> getHandoffFile(String cacheId, String relPath) async {
    final id = cacheId.trim();
    final rel = relPath.trim();
    if (id.isEmpty || rel.isEmpty) {
      throw AsrApiException('handoff path empty', 400);
    }
    final res = await _http
        .get(
          _uri(
            '/api/cache/papers/${Uri.encodeComponent(id)}/handoff/file'
            '?path=${Uri.encodeQueryComponent(rel)}',
          ),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 120));
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw AsrApiException(
        'handoff file ${res.statusCode}',
        res.statusCode,
      );
    }
    return Uint8List.fromList(res.bodyBytes);
  }

  /// design/185 — POST handoff ACK (may wipe cloud papers/).
  Future<Map<String, dynamic>> postHandoffAck(
    String cacheId, {
    required String contentHash,
    required String artifactGen,
    required int fileCount,
    String jobId = '',
    String traceId = '',
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final body = <String, Object?>{
      'ok': true,
      'content_hash': contentHash,
      'artifact_gen': artifactGen,
      'file_count': fileCount,
    };
    final jid = jobId.trim();
    final tid = traceId.trim();
    if (jid.isNotEmpty) body['job_id'] = jid;
    if (tid.isNotEmpty) body['trace_id'] = tid;
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/handoff-ack'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 60));
    return _decodeObject(res, 'handoff-ack');
  }

  /// design/410 — host: publish the WebRTC offer; returns the link id.
  Future<String> nearCreateLink(Map<String, Object?> offer) async {
    final res = await _http
        .post(
          _uri('/api/near/links'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'offer': offer}),
        )
        .timeout(const Duration(seconds: 30));
    final body = _decodeObject(res, 'near-create');
    final id = '${body['link_id'] ?? ''}'.trim();
    if (id.isEmpty) throw AsrApiException('near link id missing', res.statusCode);
    return id;
  }

  /// design/410 — joiner: take the newest open link of this account (null = none).
  Future<({String linkId, Map<String, dynamic> offer})?> nearClaimLink() async {
    final res = await _http
        .post(_uri('/api/near/links/claim'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 404) return null;
    final body = _decodeObject(res, 'near-claim');
    final offer = body['offer'];
    final id = '${body['link_id'] ?? ''}'.trim();
    if (id.isEmpty || offer is! Map) {
      throw AsrApiException('near link body incomplete', res.statusCode);
    }
    return (linkId: id, offer: Map<String, dynamic>.from(offer));
  }

  /// design/410 — joiner: hand back the WebRTC answer.
  Future<void> nearPutAnswer(String linkId, Map<String, Object?> answer) async {
    final res = await _http
        .post(
          _uri('/api/near/links/${Uri.encodeComponent(linkId)}/answer'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'answer': answer}),
        )
        .timeout(const Duration(seconds: 30));
    _decodeObject(res, 'near-answer');
  }

  /// design/410 — host polling: the answer once the joiner gave one (null = not yet).
  Future<Map<String, dynamic>?> nearPeekAnswer(String linkId) async {
    final res = await _http
        .get(
          _uri('/api/near/links/${Uri.encodeComponent(linkId)}'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 30));
    final body = _decodeObject(res, 'near-peek');
    final answer = body['answer'];
    return answer is Map ? Map<String, dynamic>.from(answer) : null;
  }

  /// design/410 — relay: post one numbered bundle of frames.
  Future<void> nearRelayPut(
    String linkId,
    String side,
    int seq,
    Uint8List bundle,
  ) async {
    final res = await _http
        .post(
          _uri('/api/near/relay/${Uri.encodeComponent(linkId)}/$side/$seq'),
          headers: await _headers(),
          body: bundle,
        )
        .timeout(const Duration(seconds: 90));
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw AsrApiException('near-relay put HTTP ${res.statusCode}', res.statusCode);
    }
  }

  /// design/410 — relay: bundle [seq] of the other side (null = not there yet).
  Future<Uint8List?> nearRelayTake(String linkId, String side, int seq) async {
    final res = await _http
        .get(
          _uri('/api/near/relay/${Uri.encodeComponent(linkId)}/$side/$seq'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 90));
    if (res.statusCode == 204) return null;
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw AsrApiException('near-relay take HTTP ${res.statusCode}', res.statusCode);
    }
    return res.bodyBytes;
  }

  /// design/410 — relay: delete what is left of this link (best effort).
  Future<void> nearRelayWipe(String linkId) async {
    try {
      await _http
          .delete(
            _uri('/api/near/relay/${Uri.encodeComponent(linkId)}'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 15));
    } catch (_) {}
  }

  /// design/410 — forget the link (best effort).
  Future<void> nearDropLink(String linkId) async {
    try {
      await _http
          .delete(
            _uri('/api/near/links/${Uri.encodeComponent(linkId)}'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 15));
    } catch (_) {}
  }

  /// design/411 — reading spots of this account changed after [since] (numbers only).
  Future<({int rev, Map<String, Map<String, dynamic>> spots})> spotsSince(
    int since,
  ) async {
    final res = await _http
        .get(_uri('/api/spots?since=$since'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'spots-since');
    final out = <String, Map<String, dynamic>>{};
    final raw = body['spots'];
    if (raw is Map) {
      for (final e in raw.entries) {
        if (e.value is Map) {
          out['${e.key}'] = Map<String, dynamic>.from(e.value as Map);
        }
      }
    }
    final rev = body['rev'];
    return (rev: rev is int ? rev : 0, spots: out);
  }

  /// design/411 — publish this device's spot in one paper.
  Future<void> spotPut(String cacheId, Map<String, Object?> spot) async {
    final res = await _http
        .put(
          _uri('/api/spots/${Uri.encodeComponent(cacheId)}'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(spot),
        )
        .timeout(const Duration(seconds: 15));
    _decodeObject(res, 'spots-put');
  }

  /// design/442 — every read-to-the-end mark of this account.
  Future<Map<String, Map<String, dynamic>>> readDoneAll() async {
    final res = await _http
        .get(_uri('/api/read-done'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'read-done');
    final out = <String, Map<String, dynamic>>{};
    final raw = body['marks'];
    if (raw is Map) {
      for (final e in raw.entries) {
        if (e.value is Map) {
          out['${e.key}'] = Map<String, dynamic>.from(e.value as Map);
        }
      }
    }
    return out;
  }

  /// design/490 — every title/kind label of this account.
  Future<Map<String, Map<String, dynamic>>> paperLabelsAll() async {
    final res = await _http
        .get(_uri('/api/paper-labels'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'paper-labels');
    final out = <String, Map<String, dynamic>>{};
    final raw = body['labels'];
    if (raw is Map) {
      for (final e in raw.entries) {
        if (e.value is Map) {
          out['${e.key}'] = Map<String, dynamic>.from(e.value as Map);
        }
      }
    }
    return out;
  }

  /// design/490 — set or clear one paper's title/kind label.
  Future<void> paperLabelsPut(String cacheId, Map<String, Object?> label) async {
    final res = await _http
        .put(
          _uri('/api/paper-labels/${Uri.encodeComponent(cacheId)}'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(label),
        )
        .timeout(const Duration(seconds: 15));
    _decodeObject(res, 'paper-labels-put');
  }

  /// design/515 — per-account AI ask prompts + pinned prompt ID.
  Future<AiPromptsRemote> fetchAiPrompts() async {
    final res = await _http
        .get(_uri('/api/ai-prompts'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'ai-prompts');
    return AiPromptsRemote.fromJson(body);
  }

  /// design/515 — save this account's AI ask prompts + pinned prompt ID.
  Future<AiPromptsRemote> pushAiPrompts({
    required List<AiAskPrompt> prompts,
    required String? pinnedId,
    required String updatedAt,
  }) async {
    final res = await _http
        .put(
          _uri('/api/ai-prompts'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'prompts': prompts.map((e) => e.toJson()).toList(),
            'pinned_id': pinnedId,
            'updated_at': updatedAt,
          }),
        )
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'ai-prompts-put');
    return AiPromptsRemote.fromJson(body);
  }

  /// design/442 — mark or un-mark one paper as read to the end.
  Future<void> readDonePut(String cacheId, Map<String, Object?> mark) async {
    final res = await _http
        .put(
          _uri('/api/read-done/${Uri.encodeComponent(cacheId)}'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(mark),
        )
        .timeout(const Duration(seconds: 15));
    _decodeObject(res, 'read-done-put');
  }


  /// design/457 — every device's library list of this account.
  Future<Map<String, Map<String, dynamic>>> libraryKeysAll() async {
    final res = await _http
        .get(_uri('/api/library-keys'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    final body = _decodeObject(res, 'library-keys');
    final out = <String, Map<String, dynamic>>{};
    final raw = body['devices'];
    if (raw is Map) {
      for (final e in raw.entries) {
        if (e.value is Map) {
          out['${e.key}'] = Map<String, dynamic>.from(e.value as Map);
        }
      }
    }
    return out;
  }

  /// design/457 — replace this device's library list.
  Future<void> libraryKeysPut(Map<String, Object?> body) async {
    final res = await _http
        .put(
          _uri('/api/library-keys'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 15));
    _decodeObject(res, 'library-keys-put');
  }

  /// design/186 — list transfer packs (metadata only).
  Future<List<Map<String, dynamic>>> listTransferPacks() async {
    final res = await _http
        .get(_uri('/api/transfer-packs'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'transfer-packs');
    final packs = map['packs'];
    if (packs is! List) return const [];
    return [
      for (final row in packs)
        if (row is Map) Map<String, dynamic>.from(row),
    ];
  }

  /// design/186 — create pending pack.
  Future<Map<String, dynamic>> createTransferPack({
    required String cacheId,
    required String title,
    required int declaredBytes,
  }) async {
    final res = await _http
        .post(
          _uri('/api/transfer-packs'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'cache_id': cacheId,
            'title': title,
            'declared_bytes': declaredBytes,
          }),
        )
        .timeout(const Duration(seconds: 30));
    return _decodeObject(res, 'transfer-pack-create');
  }

  /// design/186 — put file or chunk.
  Future<Map<String, dynamic>> putTransferPackFile({
    required String packId,
    required String path,
    required Uint8List bytes,
    int? partIndex,
    int? partTotal,
    String sha256 = '',
  }) async {
    final q = StringBuffer(
      'path=${Uri.encodeQueryComponent(path)}',
    );
    if (partIndex != null && partTotal != null) {
      q.write('&part=$partIndex&parts=$partTotal');
      if (sha256.isNotEmpty) {
        q.write('&sha256=${Uri.encodeQueryComponent(sha256)}');
      }
    }
    final res = await _http
        .put(
          _uri('/api/transfer-packs/${Uri.encodeComponent(packId)}/file?$q'),
          headers: await _headers(),
          body: bytes,
        )
        .timeout(const Duration(seconds: 120));
    return _decodeObject(res, 'transfer-pack-put');
  }

  /// design/186 — complete pack after uploads.
  Future<Map<String, dynamic>> completeTransferPack({
    required String packId,
    required Map<String, Map<String, dynamic>> files,
  }) async {
    final res = await _http
        .post(
          _uri('/api/transfer-packs/${Uri.encodeComponent(packId)}/complete'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'files': files}),
        )
        .timeout(const Duration(seconds: 120));
    return _decodeObject(res, 'transfer-pack-complete');
  }

  /// design/186 — lease + manifest for download.
  Future<Map<String, dynamic>> leaseTransferPack(String packId) async {
    final res = await _http
        .post(
          _uri('/api/transfer-packs/${Uri.encodeComponent(packId)}/lease'),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 30));
    return _decodeObject(res, 'transfer-pack-lease');
  }

  /// design/186 — download whole small file or one slice.
  Future<Uint8List> getTransferPackFile({
    required String packId,
    required String path,
    int? offset,
    int? limit,
  }) async {
    final q = StringBuffer('path=${Uri.encodeQueryComponent(path)}');
    if (offset != null) q.write('&offset=$offset');
    if (limit != null) q.write('&limit=$limit');
    final res = await _http
        .get(
          _uri('/api/transfer-packs/${Uri.encodeComponent(packId)}/file?$q'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 120));
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw AsrApiException(
        'transfer-pack file ${res.statusCode}',
        res.statusCode,
      );
    }
    return Uint8List.fromList(res.bodyBytes);
  }

  /// design/186 — delete pack after import.
  Future<Map<String, dynamic>> deleteTransferPack(String packId) async {
    final res = await _http
        .delete(
          _uri('/api/transfer-packs/${Uri.encodeComponent(packId)}'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 60));
    return _decodeObject(res, 'transfer-pack-delete');
  }

  /// design/383 — POST /api/cache/papers/{id}/sound-warm — tell the server this
  /// paper is being read now, so it can build the reference sounds.
  ///
  /// A paper opened from this phone's own disk never reaches `/open`, so the
  /// server has no way to know. Never throws: a warm we failed to ask for leaves
  /// the behaviour we already had, which is building at reading time.
  Future<String> askSoundWarm(
    String cacheId, {
    List<String> texts = const [],
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) return 'bad_cache_id';
    // design/383 — the sentences go with the ask. A paper that lives only on
    // this phone is not in the server's cache, so the cache id alone warms
    // nothing; a reference is filed under the sentence, never under the paper.
    final lines = [
      for (final one in texts.take(600))
        if (one.trim().isNotEmpty) one.trim(),
    ];
    try {
      final res = await _http
          .post(
            _uri('/api/cache/papers/${Uri.encodeComponent(id)}/sound-warm'),
            headers: await _headers(jsonBody: true),
            body: jsonEncode({'texts': lines}),
          )
          .timeout(const Duration(seconds: 30));
      if (res.statusCode < 200 || res.statusCode >= 300) {
        return 'http_${res.statusCode}';
      }
      final code = '${_decodeObject(res, 'cache/sound-warm')['warm'] ?? ''}'
          .trim();
      return code.isEmpty ? 'no_code' : code;
    } catch (_) {
      return 'ask_failed';
    }
  }

  /// POST /api/cache/papers/{id}/open — start a reading session from cache.
  Future<ReadingSession> openPaper(
    String cacheId, {
    bool translate = true,
    bool translatePoll = false,
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('cache id is empty', 400);
    }
    final q = translate ? 'translate=1' : 'translate=0';
    final pollQ = translatePoll ? '&poll=1' : '';
    final res = await _http
        .post(
          _uri('/api/cache/papers/${Uri.encodeComponent(id)}/open?$q$pollQ'),
          headers: await _headers(jsonBody: true),
          body: '{}',
        )
        .timeout(const Duration(seconds: 120));
    final map = _decodeObject(res, 'cache/open');
    final opened = ReadingSession.fromOpenJson(map);
    if (!opened.isValid) {
      throw AsrApiException('open returned empty session_id', res.statusCode);
    }
    // design/114 — refuse title-only opens (empty reader).
    // design/121 — server already refuses GCS pull failure; still guard empty payload.
    if (opened.sentenceCount < 1) {
      throw AsrApiException(
        '보관본에 문장이 없습니다. 재분석하거나 PDF를 다시 올려 주세요.',
        res.statusCode,
      );
    }
    return opened;
  }


  /// design/180+181 — GET raw PNG for one figure (hydrate; not multi data-URL window).
  Future<({String dataUrl, int bytesN, int elapsedMs, String reason})> fetchFigurePng({
    required String cacheId,
    required String figureId,
    int index = -1,
    String evidenceSource = 'hydrate_bg',
  }) async {
    final cid = cacheId.trim();
    final fid = figureId.trim();
    if (cid.isEmpty || fid.isEmpty) {
      throw AsrApiException('figure id is empty', 400);
    }
    final src = evidenceSource.trim();
    final diskName = figurePngName(cacheId: cid, figureId: fid);
    final onDisk = await _figurePng.read(diskName);
    if (onDisk != null) {
      asrEvidenceBus?.record(
        'figure_png_done',
        severity: 'boundary',
        cacheId: cid,
        stage: 'ok',
        ok: true,
        details: {
          if (index >= 0) 'index': index,
          'elapsed_ms': 0,
          'bytes_n': onDisk.length,
          'outcome': 'ok',
          'from_disk': 1,
          if (src.isNotEmpty) 'source': src,
        },
      );
      return (
        dataUrl: 'data:image/png;base64,${base64Encode(onDisk)}',
        bytesN: onDisk.length,
        elapsedMs: 0,
        reason: 'ok',
      );
    }
    asrEvidenceBus?.record(
      'figure_png_req',
      severity: 'lifecycle',
      cacheId: cid,
      stage: 'req',
      details: {
        if (index >= 0) 'index': index,
        if (src.isNotEmpty) 'source': src,
      },
    );
    final sw = Stopwatch()..start();
    try {
      final res = await _http
          .get(
            _uri(
              '/api/cache/papers/${Uri.encodeComponent(cid)}/figures/'
              '${Uri.encodeComponent(fid)}.png',
            ),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 180));
      if (res.statusCode == 401) {
        throw AsrApiException('로그인이 필요합니다.', 401);
      }
      if (res.statusCode == 404) {
        var reason = 'missing';
        try {
          final body = jsonDecode(res.body);
          if (body is Map && body['reason'] != null) {
            reason = '${body['reason']}'.trim();
            if (reason.isEmpty) reason = 'missing';
          }
        } catch (_) {}
        asrEvidenceBus?.record(
          'figure_png_done',
          severity: 'error',
          cacheId: cid,
          stage: 'miss',
          ok: false,
          httpStatus: 404,
          details: {
            if (index >= 0) 'index': index,
            'elapsed_ms': sw.elapsedMilliseconds,
            'bytes_n': 0,
            'outcome': 'missing',
            'reason': reason,
            if (src.isNotEmpty) 'source': src,
          },
        );
        throw AsrApiException('그림을 찾을 수 없습니다.', 404, reason);
      }
      if (res.statusCode < 200 || res.statusCode >= 300) {
        throw AsrApiException('그림 다운로드 실패', res.statusCode);
      }
      final bytes = res.bodyBytes;
      if (bytes.isEmpty) {
        throw AsrApiException('그림이 비어 있습니다.', 502);
      }
      final b64 = base64Encode(bytes);
      final dataUrl = 'data:image/png;base64,$b64';
      unawaited(_figurePng.write(diskName, bytes));
      asrEvidenceBus?.record(
        'figure_png_done',
        severity: 'boundary',
        cacheId: cid,
        stage: 'ok',
        ok: true,
        details: {
          if (index >= 0) 'index': index,
          'elapsed_ms': sw.elapsedMilliseconds,
          'bytes_n': bytes.length,
          'outcome': 'ok',
          if (src.isNotEmpty) 'source': src,
        },
      );
      return (
        dataUrl: dataUrl,
        bytesN: bytes.length,
        elapsedMs: sw.elapsedMilliseconds,
        reason: 'ok',
      );
    } on TimeoutException catch (e) {
      asrEvidenceBus?.record(
        'figure_png_done',
        severity: 'error',
        cacheId: cid,
        stage: 'fail',
        ok: false,
        details: {
          if (index >= 0) 'index': index,
          'elapsed_ms': sw.elapsedMilliseconds,
          'bytes_n': 0,
          'outcome': 'timeout',
          if (src.isNotEmpty) 'source': src,
        },
        message: e.toString().length > 200
            ? e.toString().substring(0, 200)
            : e.toString(),
      );
      rethrow;
    } catch (e) {
      if (e is AsrApiException) rethrow;
      asrEvidenceBus?.record(
        'figure_png_done',
        severity: 'error',
        cacheId: cid,
        stage: 'fail',
        ok: false,
        details: {
          if (index >= 0) 'index': index,
          'elapsed_ms': sw.elapsedMilliseconds,
          'bytes_n': 0,
          'outcome': 'network',
          if (src.isNotEmpty) 'source': src,
        },
        message: e.toString().length > 200
            ? e.toString().substring(0, 200)
            : e.toString(),
      );
      rethrow;
    }
  }

  /// design/129 — GET /api/session/{id}/figures/window?center=&span=
  /// Returns figure rows plus optional server-side empty reason aggregates (169l L3).
  /// [evidenceSource] distinguishes library hydrate vs reader prefetch (169n).
  Future<({List<Map<String, dynamic>> figures, Map<String, int> serverEmptyReasons})>
      fetchFigureWindow({
    required String sessionId,
    required int center,
    int span = 1,
    String cacheId = '',
    String evidenceSource = 'reader_prefetch',
  }) async {
    final sid = sessionId.trim();
    if (sid.isEmpty) {
      throw AsrApiException('session id is empty', 400);
    }
    final cid = cacheId.trim();
    final src = evidenceSource.trim();
    asrEvidenceBus?.record(
      'figure_window_req',
      severity: 'lifecycle',
      cacheId: cid,
      stage: 'req',
      details: {
        'center': center,
        'span': span,
        if (src.isNotEmpty) 'source': src,
      },
    );
    final cacheQ = cid.isEmpty
        ? ''
        : '&cache_id=${Uri.encodeQueryComponent(cid)}';
    try {
      final res = await _http
          .get(
            _uri(
              '/api/session/${Uri.encodeComponent(sid)}/figures/window'
              '?center=$center&span=$span$cacheQ',
            ),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 120));
      final map = _decodeObject(res, 'figures_window');
      final raw = map['figures'];
      final reasonsRaw = map['empty_reasons'];
      final serverEmptyReasons = <String, int>{};
      if (reasonsRaw is Map) {
        for (final entry in reasonsRaw.entries) {
          final k = '${entry.key}'.trim();
          final v = entry.value;
          if (k.isEmpty) continue;
          if (v is int) {
            serverEmptyReasons[k] = v;
          } else if (v is num) {
            serverEmptyReasons[k] = v.toInt();
          }
        }
      }
      if (raw is! List) {
        return (figures: const <Map<String, dynamic>>[], serverEmptyReasons: serverEmptyReasons);
      }
      final out = <Map<String, dynamic>>[];
      for (final item in raw) {
        if (item is Map) {
          out.add(Map<String, dynamic>.from(item));
        }
      }
      return (figures: out, serverEmptyReasons: serverEmptyReasons);
    } on TimeoutException catch (e) {
      _breadcrumbTimeout('figures_window', e);
      rethrow;
    }
  }

  /// design/99 — ingest/open query flags (mobile always sends translate explicitly).
  static String _ingestOptQuery({
    bool shadowingPractice = false,
    bool translate = true,
    bool queue = false,
  }) {
    final parts = <String>[
      if (shadowingPractice) 'shadowing_practice=1',
      translate ? 'translate=1' : 'translate=0',
      if (queue) 'queue=1',
    ];
    return '?${parts.join('&')}';
  }

  /// PATCH /api/session/{id}/cursor — best-effort sync (local UI stays source of truth on fail).
  Future<void> patchCursor({
    required String sessionId,
    int? sentenceIndex,
    int? figureIndex,
  }) async {
    final sid = sessionId.trim();
    if (sid.isEmpty) {
      throw AsrApiException('session id is empty', 400);
    }
    final body = <String, dynamic>{};
    if (sentenceIndex != null) body['sentence_index'] = sentenceIndex;
    if (figureIndex != null) body['figure_index'] = figureIndex;
    // EDGE: nothing to patch
    if (body.isEmpty) return;
    final res = await _http
        .patch(
          _uri('/api/session/${Uri.encodeComponent(sid)}/cursor'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 20));
    _decodeObject(res, 'session/cursor');
  }


  /// GET /api/tts/voices — availability + curated list (edge: missing fields → defaults).
  Future<TtsVoicesInfo> fetchTtsVoices() async {
    final res = await _http
        .get(_uri('/api/tts/voices'), headers: await _headers())
        .timeout(const Duration(seconds: 20));
    final map = _decodeObject(res, 'tts/voices');
    return TtsVoicesInfo.fromJson(map);
  }

  /// POST /api/tts — returns raw MP3 bytes (do not JSON-decode success body).
  ///
  /// EDGE: empty text refused locally; 4xx/5xx JSON errors decoded for message.
  Future<Uint8List> synthesizeTts({
    required String text,
    String? voice,
    double speakingRate = kTtsRateDefault,
    String? cacheId,
  }) async {
    if (isEmptyTtsText(text)) {
      throw AsrApiException('empty_text', 400);
    }
    final rate = clampSpeakingRate(speakingRate);
    final payload = <String, dynamic>{
      'text': text.trim(),
      'speaking_rate': rate,
      // design/343 — lets the server apply this paper's own compound names. The
      // server reads exactly as before when it is absent.
      if ((cacheId ?? '').trim().isNotEmpty) 'cache_id': cacheId!.trim(),
    };
    final v = (voice ?? '').trim();
    if (v.isNotEmpty) payload['voice'] = v;

    final headers = await _headers(jsonBody: true);
    headers['Accept'] = 'audio/mpeg, application/json';

    final res = await _http
        .post(
          _uri('/api/tts'),
          headers: headers,
          body: jsonEncode(payload),
        )
        .timeout(const Duration(seconds: 60));

    final ctHdr = (res.headers['content-type'] ?? '').toLowerCase();
    final okAudio = res.statusCode >= 200 &&
        res.statusCode < 300 &&
        (ctHdr.contains('audio') ||
            (res.bodyBytes.isNotEmpty && !ctHdr.contains('json')));
    if (okAudio) {
      if (res.bodyBytes.isEmpty) {
        throw AsrApiException('empty audio body', res.statusCode);
      }
      return res.bodyBytes;
    }

    String detail = 'tts HTTP ${res.statusCode}';
    try {
      final body = jsonDecode(res.body);
      if (body is Map) {
        if (body['message'] != null) {
          detail = '${body['message']}';
        } else if (body['error'] != null) {
          detail = '${body['error']}';
        }
      }
    } catch (_) {
      // EDGE: non-JSON error page
    }
    _breadcrumbApiFail('tts', res.statusCode, detail);
    throw AsrApiException(detail, res.statusCode);
  }


  /// GET /api/access/status
  /// design/212 — POST /api/tts/spoken (no audio).
  Future<SpokenTextResult?> fetchSpokenText(
    String text, {
    String? cacheId,
    String wholeText = '',
  }) async {
    if (isEmptyTtsText(text)) return null;
    final headers = await _headers(jsonBody: true);
    final whole = wholeText.trim();
    final res = await _http
        .post(
          _uri('/api/tts/spoken'),
          headers: headers,
          body: jsonEncode({
            'text': text.trim(),
            // design/343 — same paper names as the audio call, so the follow
            // highlight and the audio agree.
            if ((cacheId ?? '').trim().isNotEmpty) 'cache_id': cacheId!.trim(),
            // design/389 — the sentence this chunk is the front of. The server
            // lends the chunk that sentence's reference sounds.
            if (whole.isNotEmpty && whole != text.trim()) 'whole_text': whole,
          }),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'tts/spoken');
    if (map['ok'] != true) return null;
    final spoken = '${map['spoken'] ?? ''}';
    if (spoken.trim().isEmpty) return null;
    return SpokenTextResult(
      spoken: spoken,
      speakNormVersion: '${map['speak_norm_version'] ?? 'v6'}',
      spans: _followSpans(map['spans']),
      alignCode: _alignCode('${map['align_code'] ?? 'unknown'}'),
      alignTokenI: (map['align_token_i'] as num?)?.toInt() ?? -1,
      alignCursor: (map['align_cursor'] as num?)?.toInt() ?? -1,
      alignDisplayChars: (map['align_display_chars'] as num?)?.toInt() ?? -1,
      alignSpokenChars: (map['align_spoken_chars'] as num?)?.toInt() ?? -1,
      alignTokenLen: (map['align_token_len'] as num?)?.toInt() ?? -1,
      alignPieceLen: (map['align_piece_len'] as num?)?.toInt() ?? -1,
      alignDifferAt: (map['align_differ_at'] as num?)?.toInt() ?? -1,
      alignTokenShape: _alignCode('${map['align_token_shape'] ?? 'none'}'),
      alignPieceClass: _alignCode('${map['align_piece_class'] ?? 'none'}'),
      alignFullClass: _alignCode('${map['align_full_class'] ?? 'none'}'),
      alignGapLen: (map['align_gap_len'] as num?)?.toInt() ?? -1,
      alignGapShape: _alignCode('${map['align_gap_shape'] ?? 'none'}'),
      alignMatchedN: (map['align_matched_n'] as num?)?.toInt() ?? -1,
      alignTailN: (map['align_tail_n'] as num?)?.toInt() ?? -1,
      alignRenamedN: (map['align_renamed_n'] as num?)?.toInt() ?? -1,
      phoneCode: _alignCode('${map['phone_code'] ?? 'none'}'),
      phoneWordN: (map['phone_word_n'] as num?)?.toInt() ?? -1,
      phoneIpaN: (map['phone_ipa_n'] as num?)?.toInt() ?? -1,
      phoneWeightN: (map['phone_weight_n'] as num?)?.toInt() ?? -1,
      phoneFilledN: (map['phone_filled_n'] as num?)?.toInt() ?? -1,
      phoneEspeak: (map['phone_espeak'] as num?)?.toInt() ?? -1,
      phonePairs: '${map['phone_pairs'] ?? ''}',
      soundRefCode: _alignCode('${map['sound_ref_code'] ?? ''}'),
    );
  }

  /// Ask the server to load the phoneme model before the first take. `ok` only
  /// says the call went through, so the answer is the `warm` flag.
  Future<bool> warmPhonemeModel() async {
    try {
      final res = await _http
          .post(_uri('/api/stt/warm'), headers: await _headers(jsonBody: true))
          .timeout(const Duration(seconds: 120));
      final map = _decodeObject(res, 'stt/warm');
      lastWarmDetail = '${map['warm_detail'] ?? 'none'}'.trim();
      return ((map['warm'] as num?)?.toInt() ?? 0) == 1;
    } catch (e) {
      lastWarmDetail = 'call_failed';
      return false;
    }
  }

  /// design/370 — POST /api/stt/recognize. Returns the run of sounds the
  /// waveform model heard. No transcript is made: a word is judged against the
  /// native voice's own sounds, not against letters a model typed.
  Future<String?> recognizePracticeTake({
    required List<int> bytes,
    required String mime,
    SampleTakeTag? sampleTag,
    String targetPhones = '',
    String targetShares = '',
  }) async {
    if (bytes.isEmpty) return null;
    final headers = await _headers();
    headers.remove('Content-Type');
    final req = http.MultipartRequest('POST', _uri('/api/stt/recognize'));
    req.headers.addAll(headers);
    if (targetPhones.trim().isNotEmpty) {
      // design/381 — the reference sounds this take will be judged against. The
      // server has the model and the probabilities; sending the sounds rather
      // than letting it rebuild them keeps its answer lined up with the slots
      // here, in the same order, by construction.
      req.fields['target_phones'] = targetPhones.trim();
    }
    if (targetShares.trim().isNotEmpty) {
      req.fields['target_shares'] = targetShares.trim();
    }
    if (sampleTag != null) {
      // design/364 — the server keeps the audio only for tagged sample rounds.
      req.fields.addAll(sampleTag.formFields());
    }
    req.files.add(http.MultipartFile.fromBytes(
      'file',
      bytes,
      filename: mime.contains('webm') ? 'take.webm' : 'take.m4a',
      contentType: MediaType.parse(mime.isEmpty ? 'audio/mp4' : mime),
    ));
    final streamed = await req.send().timeout(const Duration(seconds: 90));
    final res = await http.Response.fromStream(streamed);
    final map = _decodeObject(res, 'stt/recognize');
    if (map['ok'] != true) return null;
    lastHeardPhones = '${map['heard_phones'] ?? ''}'.trim();
    lastWaveformPhones = (map['waveform_phones'] as num?)?.toInt() ?? -1;
    lastFillerDropped = -1;
    lastHearCode = '${map['hear_code'] ?? 'none'}'.trim();
    lastHearDetail = '${map['hear_detail'] ?? 'none'}'.trim();
    lastSlotSym = '${map['slot_sym'] ?? ''}'.trim();
    lastSlotSure = '${map['slot_sure'] ?? ''}'.trim();
    lastSlotSaid = '${map['slot_said'] ?? ''}'.trim();
    lastSlotEach = '${map['slot_each'] ?? ''}'.trim();
    lastSlotTop = '${map['slot_top'] ?? ''}'.trim();
    lastSlotFloor = '${map['slot_floor'] ?? ''}'.trim();
    lastSureCode = '${map['sure_code'] ?? 'none'}'.trim();
    return lastHeardPhones.isEmpty ? null : lastHeardPhones;
  }


  /// design/475 — POST /api/ask/voice. The spoken question written down, with
  /// the sentence on screen sent along so its words are spelled as written.
  Future<VoiceAskHeard> transcribeVoiceQuestion({
    required List<int> bytes,
    required String mime,
    String sentence = '',
    String purpose = 'question',
  }) async {
    if (bytes.isEmpty) return const VoiceAskHeard('', error: 'empty_audio');
    try {
      final headers = await _headers();
      headers.remove('Content-Type');
      final req = http.MultipartRequest('POST', _uri('/api/ask/voice'));
      req.headers.addAll(headers);
      req.fields['sentence'] = sentence;
      if (purpose != 'question') req.fields['purpose'] = purpose;
      req.files.add(http.MultipartFile.fromBytes(
        'file',
        bytes,
        filename: mime.contains('webm') ? 'question.webm' : 'question.m4a',
        contentType: MediaType.parse(mime.isEmpty ? 'audio/mp4' : mime),
      ));
      final streamed = await req.send().timeout(const Duration(seconds: 90));
      final res = await http.Response.fromStream(streamed);
      Object? body;
      try {
        body = jsonDecode(utf8.decode(res.bodyBytes));
      } catch (_) {}
      final map = body is Map ? body : const {};
      if (res.statusCode == 200 && map['ok'] == true) {
        return VoiceAskHeard('${map['text'] ?? ''}'.trim());
      }
      final error = switch (res.statusCode) {
        401 => 'auth_required',
        403 => 'access_denied',
        _ => '${map['error'] ?? 'http_${res.statusCode}'}',
      };
      _breadcrumbApiFail('ask/voice', res.statusCode, error);
      return VoiceAskHeard('', error: error);
    } on TimeoutException {
      return const VoiceAskHeard('', error: 'timeout');
    } catch (_) {
      return const VoiceAskHeard('', error: 'offline');
    }
  }

  Future<AccessStatus> fetchAccessStatus() async {
    try {
      final res = await _http
          .get(_uri('/api/access/status'), headers: await _headers())
          .timeout(const Duration(seconds: 20));
      final map = _decodeObject(res, 'access_status');
      return AccessStatus.fromJson(map);
    } on TimeoutException catch (e) {
      _breadcrumbTimeout('access_status', e);
      rethrow;
    }
  }

  /// POST /api/access/invite — redeem OTP-style code → pending.
  Future<AccessStatus> redeemInviteCode(String code) async {
    final compact = normalizeInviteCodeInput(code);
    if (compact.isEmpty) {
      throw AsrApiException('empty_code', 400);
    }
    if (compact.length != 8) {
      throw AsrApiException('bad_code', 403);
    }
    final res = await _http
        .post(
          _uri('/api/access/invite'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'code': compact}),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'access/invite');
    final access = map['access'];
    if (access is Map) {
      return AccessStatus.fromJson(Map<String, dynamic>.from(access));
    }
    return AccessStatus.fromJson(map);
  }

  /// POST /api/access/admin/mint — returns plaintext once.
  Future<String> mintInviteCode({String note = ''}) async {
    final res = await _http
        .post(
          _uri('/api/access/admin/mint'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'note': note}),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'access/mint');
    final code = '${map['code'] ?? ''}'.trim();
    if (code.isEmpty) {
      throw AsrApiException('mint returned empty code', res.statusCode);
    }
    return code;
  }

  /// GET /api/access/admin/pending
  Future<List<Map<String, dynamic>>> fetchAccessPending() async {
    final res = await _http
        .get(_uri('/api/access/admin/pending'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'access/pending');
    final raw = map['pending'];
    if (raw is! List) return const [];
    return [
      for (final item in raw)
        if (item is Map) Map<String, dynamic>.from(item),
    ];
  }

  /// GET /api/access/admin/notifications
  Future<List<Map<String, dynamic>>> fetchAccessNotifications() async {
    final res = await _http
        .get(
          _uri('/api/access/admin/notifications'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'access/notifications');
    final raw = map['events'];
    if (raw is! List) return const [];
    return [
      for (final item in raw)
        if (item is Map) Map<String, dynamic>.from(item),
    ];
  }

  /// POST /api/access/admin/decide
  Future<AccessStatus> decideAccess({
    required String uid,
    required String decision,
    String note = '',
  }) async {
    final res = await _http
        .post(
          _uri('/api/access/admin/decide'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'uid': uid.trim(),
            'decision': decision.trim(),
            'note': note,
          }),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'access/decide');
    final access = map['access'];
    if (access is Map) {
      return AccessStatus.fromJson(Map<String, dynamic>.from(access));
    }
    return AccessStatus.fromJson(map);
  }

  /// POST /api/auth/logout — clears server cookie + local token.
  Future<void> logout() async {
    try {
      final res = await _http
          .post(
            _uri('/api/auth/logout'),
            headers: await _headers(jsonBody: true),
            body: '{}',
          )
          .timeout(const Duration(seconds: 20));
      // Best-effort: even non-2xx we clear local token (edge: already expired).
      if (res.statusCode >= 200 && res.statusCode < 300) {
        await _captureSession(res);
      }
    } finally {
      await _sessions.clear();
    }
  }


  /// design/251 — DOI → OA/SI candidate URLs (device fetches bytes).
  Future<MateResolveResult> resolveMate({
    required String doi,
    required String want,
    String siStem = '',
  }) async {
    final body = <String, dynamic>{
      'doi': doi.trim(),
      'want': want.trim().isEmpty ? 'main' : want.trim(),
      if (siStem.trim().isNotEmpty) 'si_stem': siStem.trim(),
    };
    final res = await _http
        .post(
          _uri('/api/mate/resolve'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'mate/resolve');
    return MateResolveResult.fromJson(map);
  }

  /// design/41 · 148 — bibliography row → publisher / Crossref / Scholar URL.
  Future<CiteResolveResult> resolveCite(String text) async {
    final res = await _http
        .post(
          _uri('/api/cite/resolve'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'text': text}),
        )
        .timeout(const Duration(seconds: 25));
    final map = _decodeObject(res, 'cite/resolve');
    return CiteResolveResult.fromJson(map);
  }

  void close() => _http.close();


  /// design/82 — GET per-uid practice takes.
  Future<Map<String, dynamic>> fetchShadowingTakes(String cacheId) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('논문 id가 올바르지 않습니다.', 400);
    }
    final res = await _http.get(
      _uri('/api/shadowing/takes/${Uri.encodeComponent(id)}'),
      headers: await _headers(),
    );
    return _decodeObject(res, 'shadowing/takes');
  }

  /// design/82 — save take or skip.
  Future<Map<String, dynamic>> postShadowingTake(
    String cacheId, {
    required bool practiceEnabled,
    required String sentenceId,
    required int chunkIndex,
    required int chunkCount,
    required String status,
    String? blobKey,
    String? mime,
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('논문 id가 올바르지 않습니다.', 400);
    }
    final body = <String, dynamic>{
      'practice_enabled': practiceEnabled,
      'action': 'take',
      'sentence_id': sentenceId,
      'chunk_index': chunkIndex,
      'chunk_count': chunkCount,
      'status': status,
      if (blobKey != null) 'blob_key': blobKey,
      if (mime != null) 'mime': mime,
    };
    final res = await _http.post(
      _uri('/api/shadowing/takes/${Uri.encodeComponent(id)}'),
      headers: {
        ...await _headers(),
        'Content-Type': 'application/json',
      },
      body: jsonEncode(body),
    );
    return _decodeObject(res, 'shadowing/takes/post');
  }

  /// design/82 — full-pass continue playlist.
  Future<Map<String, dynamic>> continueShadowingTakes(
    String cacheId, {
    required bool practiceEnabled,
    required List<String> sentenceIds,
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('논문 id가 올바르지 않습니다.', 400);
    }
    final res = await _http.post(
      _uri('/api/shadowing/takes/${Uri.encodeComponent(id)}/continue'),
      headers: {
        ...await _headers(),
        'Content-Type': 'application/json',
      },
      body: jsonEncode({
        'practice_enabled': practiceEnabled,
        'sentence_ids': sentenceIds,
      }),
    );
    return _decodeObject(res, 'shadowing/takes/continue');
  }

  /// Upload voice bytes (reuse design/17 voice blobs).
  Future<void> putVoiceBlob(String blobKey, List<int> bytes, {String? contentType}) async {
    final key = blobKey.trim();
    if (key.isEmpty) {
      throw AsrApiException('blob key가 올바르지 않습니다.', 400);
    }
    final res = await _http.put(
      _uri('/api/voice/blobs').replace(queryParameters: {'key': key}),
      headers: {
        ...await _headers(),
        'Content-Type': contentType ?? 'application/octet-stream',
      },
      body: bytes,
    );
    if (res.statusCode == 401) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }
    if (res.statusCode >= 400) {
      throw AsrApiException('녹음 업로드에 실패했습니다.', res.statusCode);
    }
  }

  /// design/80 — GET per-uid chunk plan.
  Future<Map<String, dynamic>> fetchShadowingChunks(String cacheId) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('논문 id가 올바르지 않습니다.', 400);
    }
    try {
      final res = await _http
          .get(
            _uri('/api/shadowing/chunks/${Uri.encodeComponent(id)}'),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 45));
      return _decodeObject(res, 'shadowing/chunks');
    } on TimeoutException catch (e) {
      _breadcrumbTimeout('shadowing/chunks', e);
      rethrow;
    }
  }

  /// design/80 — backfill/retry (requires practiceEnabled true).
  /// design/113 — client timeout under Cloud Run limit so we can continue slices.
  /// design/169p — optional [round] for shadowing_build_round evidence.
  Future<Map<String, dynamic>> buildShadowingChunks(
    String cacheId, {
    required bool practiceEnabled,
    List<Map<String, dynamic>>? sentences,
    Map<String, dynamic>? prior,
    int? round,
    String? ensureId,
    String? trigger,
  }) async {
    final id = cacheId.trim();
    if (id.isEmpty) {
      throw AsrApiException('논문 id가 올바르지 않습니다.', 400);
    }
    final body = <String, dynamic>{
      'practice_enabled': practiceEnabled,
      if (sentences != null) 'sentences': sentences,
      if (prior != null && prior.isNotEmpty) 'prior': prior,
    };
    try {
      final res = await _http
          .post(
            _uri('/api/shadowing/chunks/${Uri.encodeComponent(id)}/build'),
            headers: {
              ...await _headers(),
              'Content-Type': 'application/json',
            },
            body: jsonEncode(body),
          )
          .timeout(const Duration(seconds: 150));
      final map = _decodeObject(res, 'shadowing/chunks/build');
      final plan = map['plan'];
      final st = plan is Map ? plan['status']?.toString() : null;
      final err = map['error']?.toString() ??
          (plan is Map ? plan['error']?.toString() : null);
      int progDone = -1;
      int progTotal = -1;
      if (plan is Map) {
        final prog = plan['progress'];
        if (prog is Map) {
          final pd = prog['done'];
          final pt = prog['total'];
          progDone = pd is int ? pd : (int.tryParse('$pd') ?? -1);
          progTotal = pt is int ? pt : (int.tryParse('$pt') ?? -1);
        }
        final sents = plan['sentences'];
        if (progDone < 0 && sents is Map) progDone = sents.length;
      }
      asrEvidenceBus?.record(
        'shadowing_build_round',
        cacheId: id,
        ok: map['ok'] == true && st == 'ok',
        code: (err != null && err.isNotEmpty) ? err : '',
        details: {
          'round': round ?? 0,
          'plan_status': st ?? '',
          'continue': map['continue'] == true,
          'http_ok': true,
          'done': progDone,
          'total': progTotal,
          'filled': (progDone >= 0 && progTotal > 0 && progDone >= progTotal)
              ? 1
              : 0,
          if (ensureId != null && ensureId.isNotEmpty) 'ensure_id': ensureId,
          if (trigger != null && trigger.isNotEmpty) 'trigger': trigger,
          if (err != null && err.isNotEmpty) 'error': err,
        },
      );
      return map;
    } on TimeoutException catch (e) {
      asrEvidenceBus?.record(
        'shadowing_build_round',
        cacheId: id,
        ok: false,
        code: 'timeout',
        details: {
          'round': round ?? 0,
          'plan_status': '',
          'continue': false,
          'http_ok': false,
          'error': 'timeout',
          if (ensureId != null && ensureId.isNotEmpty) 'ensure_id': ensureId,
          if (trigger != null && trigger.isNotEmpty) 'trigger': trigger,
        },
      );
      _breadcrumbTimeout('shadowing/chunks/build', e);
      rethrow;
    } on AsrApiException catch (e) {
      asrEvidenceBus?.record(
        'shadowing_build_round',
        cacheId: id,
        ok: false,
        code: 'api_fail',
        details: {
          'round': round ?? 0,
          'plan_status': '',
          'continue': false,
          'http_ok': false,
          'error': 'api_fail',
          'http_status': e.statusCode,
        },
      );
      rethrow;
    }
  }

  /// POST /api/errors/report — design/130 (fail quietly at call sites).
  Future<void> reportError({
    required String kind,
    required String message,
    String stack = '',
    String stage = '',
    String? paperTitle,
    String? cacheId,
    String platform = '',
    String appVersion = '',
  }) async {
    final res = await _http
        .post(
          _uri('/api/errors/report'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({
            'kind': kind,
            'message': message,
            'stack': stack,
            'stage': stage,
            if (paperTitle != null && paperTitle.isNotEmpty)
              'paper_title': paperTitle,
            if (cacheId != null && cacheId.isNotEmpty) 'cache_id': cacheId,
            if (platform.isNotEmpty) 'platform': platform,
            if (appVersion.isNotEmpty) 'app_version': appVersion,
          }),
        )
        .timeout(const Duration(seconds: 20));
    _decodeObject(res, 'errors/report');
  }

  /// POST /api/evidence/ingest — design/169 (write-only; no GET).
  Future<({int accepted, int dropped})> postEvidenceBatch(
    List<Map<String, dynamic>> events,
  ) async {
    final batch = events.length > 50 ? events.sublist(0, 50) : events;
    final res = await _http
        .post(
          _uri('/api/evidence/ingest'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'events': batch}),
        )
        .timeout(const Duration(seconds: 20));
    // WHY: do not use _decodeObject — evidence fail must not breadcrumb recurse.
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw AsrApiException(
        'evidence ingest HTTP ${res.statusCode}',
        res.statusCode,
      );
    }
    final body = jsonDecode(res.body);
    if (body is! Map) {
      throw AsrApiException('evidence ingest bad body', res.statusCode);
    }
    final accepted = body['accepted'] is num ? (body['accepted'] as num).toInt() : 0;
    final dropped = body['dropped'] is num ? (body['dropped'] as num).toInt() : 0;
    return (accepted: accepted, dropped: dropped);
  }

  /// GET /api/errors/admin
  Future<List<Map<String, dynamic>>> fetchAdminErrorLogs({int limit = 50}) async {
    final res = await _http
        .get(
          _uri('/api/errors/admin').replace(queryParameters: {
            'limit': '$limit',
          }),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 30));
    final map = _decodeObject(res, 'errors/admin');
    final raw = map['events'];
    if (raw is! List) return const [];
    return [
      for (final item in raw)
        if (item is Map) Map<String, dynamic>.from(item),
    ];
  }

  /// GET /api/errors/admin/badge
  Future<int> fetchAdminErrorBadge() async {
    final res = await _http
        .get(_uri('/api/errors/admin/badge'), headers: await _headers())
        .timeout(const Duration(seconds: 20));
    final map = _decodeObject(res, 'errors/admin/badge');
    final n = map['count'];
    if (n is int) return n;
    if (n is num) return n.toInt();
    return 0;
  }

  /// POST /api/errors/admin/seen
  Future<void> markAdminErrorsSeen() async {
    final res = await _http
        .post(_uri('/api/errors/admin/seen'), headers: await _headers())
        .timeout(const Duration(seconds: 20));
    _decodeObject(res, 'errors/admin/seen');
  }

  /// design/132 — cancel early ingest job (owner session). 409 = too late.
  Future<({bool cancelled, bool tooLate})> cancelIngestJob(String jobId) async {
    final jid = jobId.trim();
    if (jid.isEmpty || !RegExp(r'^job_[a-f0-9]{12}$').hasMatch(jid)) {
      throw AsrApiException('잘못된 작업 ID입니다.', 400);
    }
    final res = await _http
        .post(
          _uri('/api/ingest/jobs/${Uri.encodeComponent(jid)}/cancel'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }
    if (res.statusCode == 409) {
      return (cancelled: false, tooLate: true);
    }
    if (res.statusCode == 404) {
      // Already wiped / unknown — treat as cancelled for local cleanup.
      return (cancelled: true, tooLate: false);
    }
    if (res.statusCode == 503) {
      throw AsrApiException('지금은 취소를 사용할 수 없습니다.', 503);
    }
    final map = _decodeObject(res, 'ingest/jobs/cancel');
    return (
      cancelled: map['cancelled'] == true || map['ok'] == true,
      tooLate: false,
    );
  }

  /// design/132 — discard chunked upload session before complete.
  Future<void> cancelChunkedUpload(String uploadId) async {
    final id = uploadId.trim();
    if (id.isEmpty || !RegExp(r'^upl_[a-f0-9]{12}$').hasMatch(id)) {
      throw AsrApiException('잘못된 업로드 ID입니다.', 400);
    }
    final res = await _http
        .post(
          _uri('/api/ingest/uploads/${Uri.encodeComponent(id)}/cancel'),
          headers: await _headers(),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      throw AsrApiException('로그인이 필요합니다.', 401);
    }
    if (res.statusCode == 404) {
      return;
    }
    if (res.statusCode == 503) {
      throw AsrApiException('지금은 취소를 사용할 수 없습니다.', 503);
    }
    _decodeObject(res, 'ingest/uploads/cancel');
  }


  Future<PracticeSyncResult> fetchPracticeFocusSync() async {
    final res = await _http
        .get(_uri('/api/practice/focus/sync'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const PracticeSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'practice/focus/sync');
    final store = map['store'];
    return PracticeSyncResult(
      available: map['available'] == true,
      store: store is Map<String, dynamic>
          ? store
          : (store is Map ? Map<String, dynamic>.from(store) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<PracticeSyncResult> pushPracticeFocusSync(Map<String, dynamic> store) async {
    final res = await _http
        .put(
          _uri('/api/practice/focus/sync'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'store': store}),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const PracticeSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'practice/focus/sync');
    final merged = map['store'];
    return PracticeSyncResult(
      available: map['available'] == true,
      store: merged is Map<String, dynamic>
          ? merged
          : (merged is Map ? Map<String, dynamic>.from(merged) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<PracticeSyncResult> fetchPracticeSkillSync() async {
    final res = await _http
        .get(_uri('/api/practice/skill/sync'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const PracticeSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'practice/skill/sync');
    final store = map['store'];
    return PracticeSyncResult(
      available: map['available'] == true,
      store: store is Map<String, dynamic>
          ? store
          : (store is Map ? Map<String, dynamic>.from(store) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<PracticeSyncResult> pushPracticeSkillSync(Map<String, dynamic> store) async {
    final res = await _http
        .put(
          _uri('/api/practice/skill/sync'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'store': store}),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const PracticeSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'practice/skill/sync');
    final merged = map['store'];
    return PracticeSyncResult(
      available: map['available'] == true,
      store: merged is Map<String, dynamic>
          ? merged
          : (merged is Map ? Map<String, dynamic>.from(merged) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<BookmarksSyncResult> fetchBookmarksSync() async {
    final res = await _http
        .get(_uri('/api/bookmarks/sync'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const BookmarksSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'bookmarks/sync');
    final store = map['store'];
    return BookmarksSyncResult(
      available: map['available'] == true,
      store: store is Map<String, dynamic>
          ? store
          : (store is Map ? Map<String, dynamic>.from(store) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<BookmarksSyncResult> pushBookmarksSync(Map<String, dynamic> store) async {
    final res = await _http
        .put(
          _uri('/api/bookmarks/sync'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'store': store}),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const BookmarksSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'bookmarks/sync');
    final merged = map['store'];
    return BookmarksSyncResult(
      available: map['available'] == true,
      store: merged is Map<String, dynamic>
          ? merged
          : (merged is Map ? Map<String, dynamic>.from(merged) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<AnnotationsSyncResult> fetchAnnotationsSync() async {
    final res = await _http
        .get(_uri('/api/annotations/sync'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const AnnotationsSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'annotations/sync');
    final store = map['store'];
    return AnnotationsSyncResult(
      available: map['available'] == true,
      store: store is Map<String, dynamic>
          ? store
          : (store is Map ? Map<String, dynamic>.from(store) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  Future<AnnotationsSyncResult> pushAnnotationsSync(
    Map<String, dynamic> store,
  ) async {
    final res = await _http
        .put(
          _uri('/api/annotations/sync'),
          headers: await _headers(jsonBody: true),
          body: jsonEncode({'store': store}),
        )
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const AnnotationsSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    final map = _decodeObject(res, 'annotations/sync');
    final merged = map['store'];
    return AnnotationsSyncResult(
      available: map['available'] == true,
      store: merged is Map<String, dynamic>
          ? merged
          : (merged is Map ? Map<String, dynamic>.from(merged) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  /// design/187 — GET notes store for one-shot local archive migrate.
  Future<NotesSyncResult> fetchNotesSync() async {
    final res = await _http
        .get(_uri('/api/notes/sync'), headers: await _headers())
        .timeout(const Duration(seconds: 30));
    if (res.statusCode == 401) {
      return const NotesSyncResult(
        available: false,
        needsAuth: true,
        message: '로그인이 필요합니다.',
      );
    }
    if (res.statusCode == 409) {
      return const NotesSyncResult(
        available: false,
        message: 'notes_local_sot',
      );
    }
    final map = _decodeObject(res, 'notes/sync');
    final store = map['store'];
    return NotesSyncResult(
      available: map['available'] == true,
      store: store is Map<String, dynamic>
          ? store
          : (store is Map ? Map<String, dynamic>.from(store) : null),
      needsAuth: map['needs_auth'] == true,
      message: map['message']?.toString(),
    );
  }

  /// design/187 — confirm bookmarks device SoT; server wipes GCS store.
  Future<bool> ackBookmarksLocalMigrate({int paperN = 0}) async {
    return _ackLocalMigrate(
      '/api/bookmarks/local-migrate-ack',
      body: {'paper_n': paperN < 0 ? 0 : paperN},
    );
  }

  /// design/187 — confirm annotations device SoT.
  Future<bool> ackAnnotationsLocalMigrate({int paperN = 0}) async {
    return _ackLocalMigrate(
      '/api/annotations/local-migrate-ack',
      body: {'paper_n': paperN < 0 ? 0 : paperN},
    );
  }

  /// design/187 — confirm notes archive on device.
  Future<bool> ackNotesLocalMigrate() async {
    return _ackLocalMigrate('/api/notes/local-migrate-ack');
  }

  /// design/187 — confirm shadowing/voice on device.
  Future<bool> ackShadowingLocalMigrate() async {
    return _ackLocalMigrate('/api/shadowing/local-migrate-ack');
  }

  Future<bool> _ackLocalMigrate(
    String path, {
    Map<String, dynamic>? body,
  }) async {
    try {
      final res = await _http
          .post(
            _uri(path),
            headers: await _headers(jsonBody: true),
            body: jsonEncode(body ?? const <String, dynamic>{}),
          )
          .timeout(const Duration(seconds: 30));
      if (res.statusCode == 401 || res.statusCode == 409) return false;
      if (res.statusCode < 200 || res.statusCode >= 300) return false;
      try {
        final decoded = jsonDecode(res.body);
        if (decoded is Map) return decoded['ok'] == true;
      } catch (_) {}
      return true;
    } catch (_) {
      return false;
    }
  }

  /// design/187 — download voice blob for one-shot shadowing migrate.
  Future<Uint8List?> fetchVoiceBlob(String blobKey) async {
    final key = blobKey.trim();
    if (key.isEmpty) return null;
    try {
      final res = await _http
          .get(
            _uri('/api/voice/blobs').replace(queryParameters: {'key': key}),
            headers: await _headers(),
          )
          .timeout(const Duration(seconds: 60));
      if (res.statusCode == 401 ||
          res.statusCode == 404 ||
          res.statusCode == 409) {
        return null;
      }
      if (res.statusCode < 200 || res.statusCode >= 300) return null;
      if (res.bodyBytes.isEmpty) return null;
      return Uint8List.fromList(res.bodyBytes);
    } catch (_) {
      return null;
    }
  }

}

class AsrApiException implements Exception {
  AsrApiException(this.message, [this.statusCode, this.reason = '']);

  final String message;
  final int? statusCode;
  /// design/181 — server fail reason enum when present (e.g. figure PNG 404).
  final String reason;

  @override
  String toString() => 'AsrApiException($message, status=$statusCode)';
}

/// design/132 — user aborted upload/ingest; not a processing failure.
class UploadCancelledException implements Exception {
  @override
  String toString() => 'UploadCancelledException';
}


/// design/212 — spoken form from /api/tts/spoken.
class SpokenTextResult {
  const SpokenTextResult({
    required this.spoken,
    required this.speakNormVersion,
    this.spans = const [],
    this.alignCode = 'unknown',
    this.alignTokenI = -1,
    this.alignCursor = -1,
    this.alignDisplayChars = -1,
    this.alignSpokenChars = -1,
    this.alignTokenLen = -1,
    this.alignPieceLen = -1,
    this.alignDifferAt = -1,
    this.alignTokenShape = 'none',
    this.alignPieceClass = 'none',
    this.alignFullClass = 'none',
    this.alignGapLen = -1,
    this.alignGapShape = 'none',
    this.alignMatchedN = -1,
    this.alignTailN = -1,
    this.alignRenamedN = -1,
    this.phoneCode = 'none',
    this.phoneWordN = -1,
    this.phoneIpaN = -1,
    this.phoneWeightN = -1,
    this.phoneFilledN = -1,
    this.phoneEspeak = -1,
    this.phonePairs = '',
    this.soundRefCode = '',
  });
  final String spoken;
  final String speakNormVersion;
  final List<FollowSpan> spans;
  final String alignCode;
  final int alignTokenI;
  final int alignCursor;
  final int alignDisplayChars;
  final int alignSpokenChars;
  final int alignTokenLen;
  final int alignPieceLen;
  final int alignDifferAt;
  final String alignTokenShape;
  final String alignPieceClass;
  final String alignFullClass;
  final int alignGapLen;
  final String alignGapShape;
  final int alignMatchedN;
  final int alignTailN;
  final int alignRenamedN;
  final String phoneCode;
  final int phoneWordN;
  final int phoneIpaN;
  final int phoneWeightN;
  final int phoneFilledN;
  final int phoneEspeak;
  final String phonePairs;

  /// design/374 - what the server said about this sentence's reference sounds:
  /// `queued` or `building` while it is coming, `ready` once it is there, and a
  /// name for every way it is not coming. Empty means the server did not say,
  /// which is a build older than 0.3.415 rather than an answer.
  final String soundRefCode;
}

String _alignCode(String raw) {
  final s = raw.trim().toLowerCase();
  if (RegExp(r'^[a-z][a-z0-9_]{0,63}$').hasMatch(s)) return s;
  return 'unknown';
}

List<FollowSpan> _followSpans(Object? raw) {
  if (raw is! List) return const [];
  final out = <FollowSpan>[];
  for (final item in raw) {
    if (item is! Map) continue;
    final start = item['start'];
    final end = item['end'];
    final weight = item['weight'];
    if (start is! num || end is! num || weight is! num) continue;
    final s = start.toInt();
    final e = end.toInt();
    if (s < 0 || e < s) continue;
    out.add(FollowSpan(
      start: s,
      end: e,
      weight: weight.toInt(),
      phone: '${item['phone'] ?? ''}',
      share: '${item['share'] ?? ''}',
    ));
  }
  return out;
}
