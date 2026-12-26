import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'backend_config.dart';
import 'platform_web_helper.dart';
import 'sensitive_input.dart';

class SpeechTranscriptionResult {
  const SpeechTranscriptionResult({
    required this.transcript,
    required this.detectedLanguage,
    required this.isMock,
    this.confidence,
    this.fallbackReason,
  });

  final String transcript;
  final String detectedLanguage;
  final bool isMock;
  final double? confidence;
  final String? fallbackReason;
}

class OcrExtractedItem {
  const OcrExtractedItem({
    required this.fieldName,
    required this.value,
    this.confidence,
  });

  final String fieldName;
  final String value;
  final double? confidence;
}

class OcrExtractionResult {
  const OcrExtractionResult({
    required this.documentType,
    required this.fields,
    required this.manualReviewRequired,
    required this.isMock,
    this.confidence,
    this.fallbackReason,
  });

  final String documentType;
  final Map<String, OcrExtractedItem> fields;
  final bool manualReviewRequired;
  final bool isMock;
  final double? confidence;
  final String? fallbackReason;
}

class ReceiptRecord {
  const ReceiptRecord({
    required this.submissionId,
    required this.portalMessage,
    required this.note,
    required this.createdAt,
    this.receiptUrl,
    this.localFilePath,
  });

  final String submissionId;
  final String portalMessage;
  final String note;
  final DateTime createdAt;
  final String? receiptUrl;
  final String? localFilePath;

  ReceiptRecord copyWith({String? localFilePath}) {
    return ReceiptRecord(
      submissionId: submissionId,
      portalMessage: portalMessage,
      note: note,
      createdAt: createdAt,
      receiptUrl: receiptUrl,
      localFilePath: localFilePath ?? this.localFilePath,
    );
  }
}

/// Text-to-speech service backed by Android's native `TextToSpeech` via
/// `MethodChannel('actionvani/tts')`, with a mute toggle and strict sensitive
/// data guard.
class TtsService extends ChangeNotifier {
  static const MethodChannel _channel = MethodChannel('actionvani/tts');

  bool _muted = false;
  bool get isMuted => _muted;

  void setMuted(bool value) {
    if (_muted == value) return;
    _muted = value;
    if (_muted) {
      stop();
    }
    notifyListeners();
  }

  void toggleMute() => setMuted(!_muted);

  static String languageCodeFromLabel(String label) {
    return switch (label) {
      'हिन्दी' => 'hi',
      'ಕನ್ನಡ' => 'kn',
      _ => 'en',
    };
  }

  String? _lastUnsupportedLanguage;
  String? get lastUnsupportedLanguage => _lastUnsupportedLanguage;

  Future<bool> isLanguageVoiceAvailable(String languageCode) async {
    try {
      final ok = await _channel.invokeMethod<bool>(
        'checkLanguageAvailability',
        <String, dynamic>{'language': languageCode},
      );
      return ok == true;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<bool> speak(String text, {String languageCode = 'en'}) async {
    final clean = text.trim();
    if (_muted || clean.isEmpty) return false;
    if (SensitiveInput.containsSensitiveInput(clean)) {
      return false;
    }
    if (kIsWeb) {
      final lang = switch (languageCode) {
        'hi' => 'hi-IN',
        'kn' => 'kn-IN',
        _ => 'en-IN',
      };
      webSpeak(clean, languageCode: lang);
      _lastUnsupportedLanguage = null;
      return true;
    }
    try {
      final ok = await _channel.invokeMethod<bool>('speak', <String, dynamic>{
        'text': clean,
        'language': languageCode,
      });
      if (ok != true) {
        _lastUnsupportedLanguage = languageCode;
      } else {
        _lastUnsupportedLanguage = null;
      }
      return ok == true;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> stop() async {
    if (kIsWeb) {
      webStopSpeak();
      return;
    }
    try {
      await _channel.invokeMethod<bool>('stop');
    } on PlatformException {
      // Safe no-op on unsupported platforms.
    } on MissingPluginException {
      // Safe no-op in tests / desktop.
    }
  }
}

/// Handles Android audio capture and HTTP upload to `/api/speech/transcribe`.
class VoiceInputService {
  VoiceInputService({String? httpBaseUrl, HttpClient Function()? clientFactory})
    : _explicitHttpBaseUrl = httpBaseUrl,
      _clientFactory = clientFactory ?? HttpClient.new;

  static const MethodChannel _channel = MethodChannel('actionvani/audio');
  final String? _explicitHttpBaseUrl;
  String get _httpBaseUrl => _explicitHttpBaseUrl ?? BackendConfig.httpBaseUrl;
  final HttpClient Function() _clientFactory;

  Future<bool> ensureMicrophonePermission() async {
    if (kIsWeb) return true;
    try {
      final has = await _channel.invokeMethod<bool>('hasPermission') ?? false;
      if (has) return true;
      return await _channel.invokeMethod<bool>('requestPermission') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<String?> startRecording() async {
    if (kIsWeb) {
      final ok = await webStartAudioRecording();
      return ok ? '__web_audio__' : null;
    }
    try {
      return await _channel.invokeMethod<String>('startRecording');
    } on PlatformException {
      return null;
    } on MissingPluginException {
      return null;
    }
  }

  Future<String?> stopRecording() async {
    if (kIsWeb) {
      _lastWebAudioBytes = await webStopAudioRecording();
      return _lastWebAudioBytes != null ? '__web_audio__.webm' : null;
    }
    try {
      return await _channel.invokeMethod<String>('stopRecording');
    } on PlatformException {
      return null;
    } on MissingPluginException {
      return null;
    }
  }

  Future<bool> playAudio(String path) async {
    if (path.trim().isEmpty) return false;
    try {
      final ok = await _channel.invokeMethod<bool>('playAudio', <String, dynamic>{
        'path': path,
      });
      return ok == true;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> stopPlayback() async {
    try {
      await _channel.invokeMethod<bool>('stopPlayback');
    } on PlatformException {
      // Safe no-op.
    } on MissingPluginException {
      // Safe no-op.
    }
  }

  static Uint8List? _lastWebAudioBytes;

  Future<SpeechTranscriptionResult> uploadAudioFile(
    File audioFile, {
    String? languageCode,
    String? authToken,
  }) async {
    final Uint8List bytes;
    final String filename;
    if (kIsWeb) {
      final webBytes = _lastWebAudioBytes;
      _lastWebAudioBytes = null;
      if (webBytes == null || webBytes.isEmpty) {
        throw StateError('Recorded audio is empty.');
      }
      bytes = webBytes;
      filename = 'browser_recording.webm';
      final headers = <String, String>{
        'Content-Type': 'application/octet-stream',
        'X-Filename': filename,
      };
      if (authToken != null && authToken.trim().isNotEmpty) {
        headers['Authorization'] = 'Bearer ${authToken.trim()}';
      }
      if (languageCode != null && languageCode.isNotEmpty) {
        headers['X-Language'] = languageCode;
      }
      final resp = await webFetch(
        method: 'POST',
        url: '$_httpBaseUrl/api/speech/transcribe',
        headers: headers,
        bodyBytes: bytes,
        timeout: const Duration(seconds: 60),
      );
      if (resp.statusCode != 200) {
        throw StateError('Speech transcription failed (${resp.statusCode}).');
      }
      final json = jsonDecode(utf8.decode(resp.bodyBytes)) as Map<String, dynamic>;
      return SpeechTranscriptionResult(
        transcript: SensitiveInput.sanitizeDisplayText(
          json['transcript'] as String?,
        ),
        detectedLanguage: (json['detected_language'] as String?) ?? 'en',
        isMock: json['is_mock'] == true,
        confidence: (json['confidence'] as num?)?.toDouble(),
        fallbackReason: json['fallback_reason'] as String?,
      );
    }

    if (!await audioFile.exists()) {
      throw StateError('Recorded audio file does not exist.');
    }
    bytes = await audioFile.readAsBytes();
    filename = audioFile.uri.pathSegments.last;
    if (bytes.isEmpty) {
      throw StateError('Recorded audio file is empty.');
    }

    final client = _clientFactory()
      ..connectionTimeout = const Duration(seconds: 6);
    try {
      final uri = Uri.parse('$_httpBaseUrl/api/speech/transcribe');
      final req = await client.postUrl(uri).timeout(const Duration(seconds: 6));
      req.headers.set('Content-Type', 'application/octet-stream');
      req.headers.set('X-Filename', audioFile.uri.pathSegments.last);
      if (authToken != null && authToken.trim().isNotEmpty) {
        req.headers.set('Authorization', 'Bearer ${authToken.trim()}');
      }
      if (languageCode != null && languageCode.isNotEmpty) {
        req.headers.set('X-Language', languageCode);
      }
      req.add(bytes);
      final resp = await req.close().timeout(const Duration(seconds: 60));
      final bodyText = await utf8.decodeStream(resp);
      if (resp.statusCode != 200) {
        throw StateError('Speech transcription failed (${resp.statusCode}).');
      }
      final json = jsonDecode(bodyText) as Map<String, dynamic>;
      return SpeechTranscriptionResult(
        transcript: SensitiveInput.sanitizeDisplayText(
          json['transcript'] as String?,
        ),
        detectedLanguage: (json['detected_language'] as String?) ?? 'en',
        isMock: json['is_mock'] == true,
        confidence: (json['confidence'] as num?)?.toDouble(),
        fallbackReason: json['fallback_reason'] as String?,
      );
    } finally {
      client.close(force: true);
    }
  }
}

class PickedDocument {
  const PickedDocument({
    required this.path,
    required this.name,
    required this.size,
    required this.mimeType,
    this.bytes,
  });

  final String path;
  final String name;
  final int size;
  final String mimeType;
  final Uint8List? bytes;
}

/// Validates and uploads document files to `/api/ocr/extract` for user-reviewed
/// field extraction, plus native Android document/camera picking.
class DocumentOcrService {
  DocumentOcrService({String? httpBaseUrl, HttpClient Function()? clientFactory})
    : _explicitHttpBaseUrl = httpBaseUrl,
      _clientFactory = clientFactory ?? HttpClient.new;

  static const MethodChannel _docChannel = MethodChannel('actionvani/documents');

  Future<PickedDocument?> pickDocument() async {
    if (kIsWeb) {
      final list = await webPickFiles(multiple: false);
      if (list.isEmpty) return null;
      final f = list.first;
      return PickedDocument(
        path: f.name,
        name: f.name,
        size: f.size,
        mimeType: f.mimeType,
        bytes: f.bytes,
      );
    }
    try {
      final res = await _docChannel.invokeMapMethod<String, dynamic>('pickDocument');
      if (res == null) return null;
      final path = res['path'] as String?;
      if (path == null || path.isEmpty) return null;
      return PickedDocument(
        path: path,
        name: (res['name'] as String?) ?? 'document',
        size: (res['size'] as int?) ?? 0,
        mimeType: (res['mimeType'] as String?) ?? 'application/octet-stream',
      );
    } on PlatformException {
      return null;
    } on MissingPluginException {
      return null;
    }
  }

  Future<List<PickedDocument>> pickDocuments() async {
    if (kIsWeb) {
      final list = await webPickFiles(multiple: true);
      return list
          .map(
            (f) => PickedDocument(
              path: f.name,
              name: f.name,
              size: f.size,
              mimeType: f.mimeType,
              bytes: f.bytes,
            ),
          )
          .toList(growable: false);
    }
    try {
      final rawList = await _docChannel.invokeListMethod<dynamic>('pickDocuments');
      if (rawList == null || rawList.isEmpty) return const <PickedDocument>[];
      final docs = <PickedDocument>[];
      for (final item in rawList) {
        if (item is Map) {
          final path = item['path'] as String?;
          if (path != null && path.isNotEmpty) {
            docs.add(
              PickedDocument(
                path: path,
                name: (item['name'] as String?) ?? 'document',
                size: (item['size'] as int?) ?? 0,
                mimeType:
                    (item['mimeType'] as String?) ?? 'application/octet-stream',
              ),
            );
          }
        }
      }
      return docs;
    } on PlatformException {
      return const <PickedDocument>[];
    } on MissingPluginException {
      return const <PickedDocument>[];
    }
  }

  Future<PickedDocument?> capturePhoto() async {
    try {
      final res = await _docChannel.invokeMapMethod<String, dynamic>('capturePhoto');
      if (res == null) return null;
      final path = res['path'] as String?;
      if (path == null || path.isEmpty) return null;
      return PickedDocument(
        path: path,
        name: (res['name'] as String?) ?? 'camera.jpg',
        size: (res['size'] as int?) ?? 0,
        mimeType: (res['mimeType'] as String?) ?? 'image/jpeg',
      );
    } on PlatformException {
      return null;
    } on MissingPluginException {
      return null;
    }
  }

  static const Set<String> allowedExtensions = <String>{
    '.jpg',
    '.jpeg',
    '.png',
    '.bmp',
    '.tiff',
    '.tif',
    '.webp',
    '.pdf',
  };
  static const int maxBytes = 20 * 1024 * 1024;

  final String? _explicitHttpBaseUrl;
  String get _httpBaseUrl => _explicitHttpBaseUrl ?? BackendConfig.httpBaseUrl;
  final HttpClient Function() _clientFactory;

  Future<OcrExtractionResult> extractDocument(
    File documentFile, {
    String? authToken,
    Uint8List? rawBytes,
  }) async {
    final name = documentFile.uri.pathSegments.isNotEmpty
        ? documentFile.uri.pathSegments.last
        : 'document.png';
    final dotIdx = name.lastIndexOf('.');
    final ext = dotIdx >= 0 ? name.substring(dotIdx).toLowerCase() : '';
    if (!allowedExtensions.contains(ext)) {
      throw ArgumentError('Unsupported document file type: $ext');
    }
    final Uint8List bytes;
    if (kIsWeb && rawBytes != null) {
      bytes = rawBytes;
    } else {
      if (!await documentFile.exists()) {
        throw StateError('Selected document file does not exist.');
      }
      bytes = await documentFile.readAsBytes();
    }
    if (bytes.isEmpty) {
      throw StateError('Selected document is empty.');
    }
    if (bytes.length > maxBytes) {
      throw StateError('Document exceeds the 20 MB upload limit.');
    }

    final client = _clientFactory()
      ..connectionTimeout = const Duration(seconds: 6);
    try {
      final uri = Uri.parse('$_httpBaseUrl/api/ocr/extract');
      final req = await client.postUrl(uri).timeout(const Duration(seconds: 6));
      req.headers.set('Content-Type', 'application/octet-stream');
      req.headers.set('X-Filename', name);
      if (authToken != null && authToken.trim().isNotEmpty) {
        req.headers.set('Authorization', 'Bearer ${authToken.trim()}');
      }
      req.add(bytes);
      final resp = await req.close().timeout(const Duration(seconds: 25));
      final bodyText = await utf8.decodeStream(resp);
      if (resp.statusCode != 200) {
        throw StateError('Document extraction failed (${resp.statusCode}).');
      }
      final json = jsonDecode(bodyText) as Map<String, dynamic>;
      final rawFields =
          (json['extracted_fields'] as Map<String, dynamic>?) ??
          const <String, dynamic>{};
      final parsedFields = <String, OcrExtractedItem>{};
      rawFields.forEach((key, val) {
        if (val is Map<String, dynamic>) {
          final rawValue = (val['value'] as String?) ?? '';
          if (rawValue.isNotEmpty &&
              !SensitiveInput.containsSensitiveInput(rawValue)) {
            parsedFields[key] = OcrExtractedItem(
              fieldName: (val['field_name'] as String?) ?? key,
              value: rawValue,
              confidence: (val['confidence'] as num?)?.toDouble(),
            );
          }
        }
      });

      return OcrExtractionResult(
        documentType: (json['document_type'] as String?) ?? 'other',
        fields: parsedFields,
        manualReviewRequired: json['manual_review_required'] != false,
        isMock: json['is_mock'] == true,
        confidence: (json['confidence'] as num?)?.toDouble(),
        fallbackReason: json['fallback_reason'] as String?,
      );
    } finally {
      client.close(force: true);
    }
  }
}

/// Downloads and verifies actual local demonstration acknowledgement files from
/// `/api/receipts/{submissionId}`.
class ReceiptService {
  ReceiptService({
    String? httpBaseUrl,
    HttpClient Function()? clientFactory,
    Directory? storageDirectory,
  }) : _explicitHttpBaseUrl = httpBaseUrl,
       _clientFactory = clientFactory ?? HttpClient.new,
       _storageDirectory = storageDirectory;

  final String? _explicitHttpBaseUrl;
  String get _httpBaseUrl => _explicitHttpBaseUrl ?? BackendConfig.httpBaseUrl;
  final HttpClient Function() _clientFactory;
  final Directory? _storageDirectory;

  Future<File> downloadAcknowledgement(
    String submissionId, {
    String? authToken,
  }) async {
    if (!RegExp(r'^[A-Za-z0-9_-]{3,64}$').hasMatch(submissionId)) {
      throw ArgumentError('Invalid submission identifier.');
    }
    final client = _clientFactory()
      ..connectionTimeout = const Duration(seconds: 6);
    try {
      final uri = Uri.parse('$_httpBaseUrl/api/receipts/$submissionId');
      final req = await client.getUrl(uri).timeout(const Duration(seconds: 6));
      if (authToken != null && authToken.trim().isNotEmpty) {
        req.headers.set('Authorization', 'Bearer ${authToken.trim()}');
      }
      final resp = await req.close().timeout(const Duration(seconds: 15));
      if (resp.statusCode != 200) {
        throw StateError(
          'Acknowledgement is not available (${resp.statusCode}).',
        );
      }
      final bytes = await resp.fold<List<int>>(
        <int>[],
        (acc, chunk) => acc..addAll(chunk),
      );
      if (bytes.isEmpty) {
        throw StateError('Downloaded acknowledgement file is empty.');
      }
      final dir = _storageDirectory ?? Directory.systemTemp;
      if (!await dir.exists()) {
        await dir.create(recursive: true);
      }
      final file = File(
        '${dir.path}${Platform.pathSeparator}${submissionId}_acknowledgement.txt',
      );
      await file.writeAsBytes(bytes, flush: true);
      return file;
    } finally {
      client.close(force: true);
    }
  }
}

class AuthUserSession {
  const AuthUserSession({
    required this.userId,
    required this.email,
    required this.fullName,
    required this.token,
  });

  final String userId;
  final String email;
  final String fullName;
  final String token;

  factory AuthUserSession.fromJson(Map<String, dynamic> json) {
    return AuthUserSession(
      userId: (json['user_id'] ?? '').toString(),
      email: (json['email'] ?? '').toString(),
      fullName: (json['full_name'] ?? '').toString(),
      token: (json['token'] ?? '').toString(),
    );
  }
}

class UploadedDocumentRecord {
  const UploadedDocumentRecord({
    required this.documentId,
    required this.filename,
    required this.category,
    required this.verified,
    required this.isMock,
    required this.extractedFields,
    required this.verifiedFields,
    this.documentType = 'other',
    this.processingStatus = 'completed',
    this.ocrEngine = 'easyocr',
    this.ocrStatus = 'completed',
    this.extractionStatus = 'completed',
    this.pageCount = 1,
    this.fileSize = 0,
    this.processingDurationMs = 0,
    this.errorDetails,
    this.confidence,
    this.sourcePage,
    this.fallbackReason,
    this.createdAt,
  });

  final String documentId;
  final String filename;
  final String category;
  final bool verified;
  final bool isMock;
  final Map<String, String> extractedFields;
  final Map<String, String> verifiedFields;
  final String documentType;
  final String processingStatus;
  final String ocrEngine;
  final String ocrStatus;
  final String extractionStatus;
  final int pageCount;
  final int fileSize;
  final int processingDurationMs;
  final String? errorDetails;
  final double? confidence;
  final int? sourcePage;
  final String? fallbackReason;
  final String? createdAt;

  factory UploadedDocumentRecord.fromJson(Map<String, dynamic> json) {
    Map<String, String> parseMap(dynamic raw) {
      if (raw is! Map) return const {};
      return raw.map((k, v) {
        final rawVal = v is Map ? v['value'] : v;
        return MapEntry(
          k.toString(),
          SensitiveInput.sanitizeDisplayText(rawVal?.toString()),
        );
      });
    }

    return UploadedDocumentRecord(
      documentId: (json['document_id'] ?? '').toString(),
      filename: (json['filename'] ?? 'document').toString(),
      category: (json['category'] ?? 'general').toString(),
      verified: json['verified'] == true,
      isMock: json['is_mock'] == true,
      extractedFields: parseMap(json['fields'] ?? json['extracted_fields']),
      verifiedFields: parseMap(json['verified_fields']),
      documentType: (json['document_type'] ?? 'other').toString(),
      processingStatus: (json['processing_status'] ?? 'completed').toString(),
      ocrEngine: (json['ocr_engine'] ?? 'easyocr').toString(),
      ocrStatus: (json['ocr_status'] ?? 'completed').toString(),
      extractionStatus: (json['extraction_status'] ?? 'completed').toString(),
      pageCount: (json['page_count'] as num?)?.toInt() ?? 1,
      fileSize: (json['file_size'] as num?)?.toInt() ?? 0,
      processingDurationMs:
          (json['processing_duration_ms'] as num?)?.toInt() ?? 0,
      errorDetails: json['error_details']?.toString(),
      confidence: (json['confidence'] as num?)?.toDouble(),
      sourcePage: (json['source_page'] as num?)?.toInt(),
      fallbackReason: json['fallback_reason']?.toString(),
      createdAt: json['created_at']?.toString(),
    );
  }
}

class ProfileConflictItem {
  const ProfileConflictItem({
    required this.field,
    required this.values,
    required this.documentIds,
  });

  final String field;
  final List<String> values;
  final List<String> documentIds;

  factory ProfileConflictItem.fromJson(Map<String, dynamic> json) {
    return ProfileConflictItem(
      field: (json['field'] ?? '').toString(),
      values: (json['values'] as List<dynamic>? ?? const [])
          .map((e) => SensitiveInput.sanitizeDisplayText(e?.toString()))
          .toList(),
      documentIds: (json['document_ids'] as List<dynamic>? ?? const [])
          .map((e) => e.toString())
          .toList(),
    );
  }
}

class VerifiedProfileSummary {
  const VerifiedProfileSummary({
    required this.scheme,
    required this.fields,
    required this.documents,
    required this.conflicts,
  });

  final String scheme;
  final Map<String, String> fields;
  final List<UploadedDocumentRecord> documents;
  final List<ProfileConflictItem> conflicts;

  factory VerifiedProfileSummary.fromJson(Map<String, dynamic> json) {
    final rawFields = json['fields'];
    final fields = rawFields is Map
        ? rawFields.map((k, v) {
            final rawVal = v is Map ? v['value'] : v;
            return MapEntry(
              k.toString(),
              SensitiveInput.sanitizeDisplayText(rawVal?.toString()),
            );
          })
        : const <String, String>{};
    final rawConflicts = json['conflicts'] as List<dynamic>? ?? const [];
    final conflicts = rawConflicts
        .map((c) {
          if (c is Map<String, dynamic>) {
            return ProfileConflictItem.fromJson(c);
          }
          return ProfileConflictItem(
            field: c.toString(),
            values: const ['Conflicting value in uploaded documents'],
            documentIds: const [],
          );
        })
        .toList();
    return VerifiedProfileSummary(
      scheme: (json['scheme'] ?? 'ssp').toString(),
      fields: fields,
      documents: (json['documents'] as List<dynamic>? ?? const [])
          .whereType<Map<String, dynamic>>()
          .map(UploadedDocumentRecord.fromJson)
          .toList(),
      conflicts: conflicts,
    );
  }
}

/// Persistent user registration, login, document vault, and verified profile
/// API client backed by FastAPI `/api/auth/*`, `/api/documents/*`, and `/api/profile`.
class SavedPdfResult {
  const SavedPdfResult({
    required this.tempFile,
    required this.displayPath,
    this.contentUri,
  });

  final File tempFile;
  final String displayPath;
  final String? contentUri;
}

const MethodChannel _documentsPdfChannel = MethodChannel('actionvani/documents');

Future<SavedPdfResult> savePdfBytesToPhoneDownloads({
  required List<int> bytes,
  required String fileName,
  File? tempFile,
}) async {
  if (kIsWeb) {
    webDownloadBlob(
      bytes: Uint8List.fromList(bytes),
      fileName: fileName,
      mimeType: 'application/pdf',
    );
    return SavedPdfResult(
      tempFile: File(fileName),
      displayPath: 'Browser Downloads/$fileName',
    );
  }
  final fallbackFile = tempFile ??
      File('${Directory.systemTemp.path}${Platform.pathSeparator}$fileName');
  if (!await fallbackFile.exists()) {
    await fallbackFile.writeAsBytes(bytes, flush: true);
  }
  if (Platform.isAndroid) {
    try {
      final res = await _documentsPdfChannel.invokeMapMethod<String, dynamic>(
        'savePdfToDownloads',
        <String, dynamic>{
          'bytes': Uint8List.fromList(bytes),
          'fileName': fileName,
        },
      );
      if (res != null && (res['displayPath'] ?? '').toString().isNotEmpty) {
        return SavedPdfResult(
          tempFile: fallbackFile,
          displayPath: res['displayPath'].toString(),
          contentUri: res['uri']?.toString(),
        );
      }
    } catch (_) {
      // Fallback to temp file path when platform channel is unavailable (e.g. unit tests)
    }
  }
  return SavedPdfResult(tempFile: fallbackFile, displayPath: fallbackFile.path);
}

Future<bool> openSavedPdfUri(String? uri) async {
  if (uri == null || uri.isEmpty || !Platform.isAndroid) return false;
  try {
    final ok = await _documentsPdfChannel.invokeMethod<bool>(
      'openPdf',
      <String, dynamic>{'uri': uri},
    );
    return ok == true;
  } catch (_) {
    return false;
  }
}

class AuthProfileService {
  AuthProfileService({
    String? httpBaseUrl,
    HttpClient Function()? clientFactory,
  }) : _explicitHttpBaseUrl = httpBaseUrl,
       _clientFactory = clientFactory ?? HttpClient.new;

  final String? _explicitHttpBaseUrl;
  String get _httpBaseUrl => _explicitHttpBaseUrl ?? BackendConfig.httpBaseUrl;
  final HttpClient Function() _clientFactory;

  Future<AuthUserSession> register({
    required String email,
    required String fullName,
    required String password,
  }) async {
    final json = await _postJson(
      '/api/auth/register',
      body: <String, dynamic>{
        'email': email.trim(),
        'full_name': fullName.trim(),
        'password': password,
      },
    );
    return AuthUserSession.fromJson(json);
  }

  Future<AuthUserSession> login({
    required String email,
    required String password,
  }) async {
    final json = await _postJson(
      '/api/auth/login',
      body: <String, dynamic>{
        'email': email.trim(),
        'password': password,
      },
    );
    return AuthUserSession.fromJson(json);
  }

  Future<AuthUserSession> validateToken({required String authToken}) async {
    final json = await _getJson('/api/auth/me', authToken: authToken);
    return AuthUserSession(
      userId: (json['user_id'] as String?) ?? '',
      email: (json['email'] as String?) ?? '',
      fullName: (json['full_name'] as String?) ?? '',
      token: authToken,
    );
  }

  Future<void> logout({required String authToken}) async {
    await _postJson(
      '/api/auth/logout',
      authToken: authToken,
      body: const <String, dynamic>{},
    );
  }

  Future<UploadedDocumentRecord> uploadDocument({
    required String authToken,
    required File file,
    String category = 'general',
    String? filename,
  }) async {
    if (!await file.exists()) {
      throw StateError('Selected document file does not exist.');
    }
    final bytes = await file.readAsBytes();
    final resolvedName = (filename != null && filename.trim().isNotEmpty)
        ? filename.trim()
        : file.uri.pathSegments.last;
    return uploadDocumentBytes(
      authToken: authToken,
      bytes: bytes,
      filename: resolvedName,
      category: category,
    );
  }

  Future<UploadedDocumentRecord> uploadDocumentBytes({
    required String authToken,
    required Uint8List bytes,
    required String filename,
    String category = 'general',
  }) async {
    if (bytes.isEmpty) {
      throw StateError('Selected document file is empty.');
    }
    if (bytes.length > 20 * 1024 * 1024) {
      throw StateError('Selected document exceeds 20 MB limit.');
    }
    final resolvedName = filename.trim().isNotEmpty ? filename.trim() : 'document';
    if (kIsWeb) {
      final resp = await webFetch(
        method: 'POST',
        url: '$_httpBaseUrl/api/documents/upload',
        headers: <String, String>{
          'Authorization': 'Bearer $authToken',
          'Content-Type': 'application/octet-stream',
          'X-Filename': resolvedName,
          'X-Document-Category': category,
        },
        bodyBytes: bytes,
        timeout: const Duration(seconds: 60),
      );
      final bodyText = utf8.decode(resp.bodyBytes);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return UploadedDocumentRecord.fromJson(
        jsonDecode(bodyText) as Map<String, dynamic>,
      );
    }
    final client = _clientFactory();
    try {
      final uri = Uri.parse('$_httpBaseUrl/api/documents/upload');
      final req = await client.postUrl(uri);
      req.headers.set('Authorization', 'Bearer $authToken');
      req.headers.set('Content-Type', 'application/octet-stream');
      req.headers.set('X-Filename', resolvedName);
      req.headers.set('X-Document-Category', category);
      req.add(bytes);
      final resp = await req.close().timeout(const Duration(seconds: 60));
      final bodyText = await utf8.decodeStream(resp);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return UploadedDocumentRecord.fromJson(
        jsonDecode(bodyText) as Map<String, dynamic>,
      );
    } finally {
      client.close(force: true);
    }
  }

  /// Uploads a batch of files independently so a failure on one file never
  /// blocks or discards the remaining files.
  Future<List<({File file, UploadedDocumentRecord? record, String? error})>>
  uploadDocumentsBatch({
    required String authToken,
    required List<({File file, String category})> items,
    Map<int, Uint8List>? rawBytesByIndex,
    void Function(int index, String status, {UploadedDocumentRecord? record, String? error})?
    onItemUpdate,
  }) async {
    final results =
        <({File file, UploadedDocumentRecord? record, String? error})>[];
    for (var i = 0; i < items.length; i++) {
      final item = items[i];
      onItemUpdate?.call(i, 'uploading');
      try {
        final raw = rawBytesByIndex?[i];
        final rec = raw != null
            ? await uploadDocumentBytes(
                authToken: authToken,
                bytes: raw,
                filename: item.file.uri.pathSegments.isNotEmpty
                    ? item.file.uri.pathSegments.last
                    : 'document',
                category: item.category,
              )
            : await uploadDocument(
                authToken: authToken,
                file: item.file,
                category: item.category,
              );
        final finalStatus = rec.ocrStatus == 'failed'
            ? 'failed'
            : (rec.extractedFields.isEmpty ? 'review_required' : 'extraction_completed');
        onItemUpdate?.call(
          i,
          finalStatus,
          record: rec,
          error: rec.errorDetails,
        );
        results.add((file: item.file, record: rec, error: rec.errorDetails));
      } catch (e) {
        final err = e.toString().replaceFirst('Bad state: ', '');
        onItemUpdate?.call(i, 'failed', error: err);
        results.add((file: item.file, record: null, error: err));
      }
    }
    return results;
  }

  Future<List<UploadedDocumentRecord>> listDocuments(String authToken) async {
    final json = await _getJson('/api/documents', authToken: authToken);
    return (json['documents'] as List<dynamic>? ?? const [])
        .whereType<Map<String, dynamic>>()
        .map(UploadedDocumentRecord.fromJson)
        .toList();
  }

  Future<UploadedDocumentRecord> verifyDocument({
    required String authToken,
    required String documentId,
    required Map<String, String> correctedFields,
  }) async {
    final json = await _sendJson(
      method: 'PUT',
      path: '/api/documents/$documentId/verify',
      authToken: authToken,
      body: <String, dynamic>{'corrected_fields': correctedFields},
    );
    return UploadedDocumentRecord.fromJson(json);
  }

  Future<void> deleteDocument({
    required String authToken,
    required String documentId,
  }) async {
    await _sendJson(
      method: 'DELETE',
      path: '/api/documents/$documentId',
      authToken: authToken,
    );
  }

  Future<Map<String, dynamic>> reprocessDocument({
    required String authToken,
    required String documentId,
  }) async {
    return _sendJson(
      method: 'POST',
      path: '/api/documents/$documentId/reprocess',
      authToken: authToken,
    );
  }

  Future<Map<String, dynamic>> reprocessAllDocuments({
    required String authToken,
  }) async {
    return _sendJson(
      method: 'POST',
      path: '/api/documents/reprocess',
      authToken: authToken,
    );
  }

  Future<Map<String, dynamic>> getPortalAccount({
    required String authToken,
    String portalOrigin = 'http://localhost:3000',
  }) async {
    final encoded = Uri.encodeQueryComponent(portalOrigin);
    return _sendJson(
      method: 'GET',
      path: '/api/portal/account?portal_origin=$encoded',
      authToken: authToken,
    );
  }

  Future<Map<String, dynamic>> linkPortalAccount({
    required String authToken,
    required String portalUsername,
    String portalOrigin = 'http://localhost:3000',
    String accountLabel = 'NSSAP Applicant Account',
  }) async {
    return _sendJson(
      method: 'POST',
      path: '/api/portal/account',
      authToken: authToken,
      body: <String, dynamic>{
        'portal_origin': portalOrigin,
        'portal_username': portalUsername,
        'account_label': accountLabel,
      },
    );
  }

  Future<Map<String, dynamic>> unlinkPortalAccount({
    required String authToken,
    String portalOrigin = 'http://localhost:3000',
  }) async {
    final encoded = Uri.encodeQueryComponent(portalOrigin);
    return _sendJson(
      method: 'DELETE',
      path: '/api/portal/account?portal_origin=$encoded',
      authToken: authToken,
    );
  }

  Future<List<int>> downloadDocumentBytes({
    required String authToken,
    required String documentId,
  }) async {
    final client = _clientFactory();
    try {
      final uri = Uri.parse('$_httpBaseUrl/api/documents/$documentId/file');
      final req = await client.getUrl(uri);
      req.headers.set('Authorization', 'Bearer $authToken');
      final resp = await req.close().timeout(const Duration(seconds: 20));
      if (resp.statusCode != 200) {
        throw StateError('Document preview unavailable (${resp.statusCode}).');
      }
      return await resp.fold<List<int>>(
        <int>[],
        (acc, chunk) => acc..addAll(chunk),
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<VerifiedProfileSummary> getProfile({
    required String authToken,
    String scheme = 'ssp',
  }) async {
    final json = await _getJson(
      '/api/profile?scheme=$scheme',
      authToken: authToken,
    );
    return VerifiedProfileSummary.fromJson(json);
  }

  Future<Map<String, dynamic>> updateDocumentCategory({
    required String authToken,
    required String documentId,
    required String category,
  }) {
    return _sendJson(
      method: 'PATCH',
      path: '/api/documents/$documentId/category',
      body: {'category': category},
      authToken: authToken,
    );
  }

  Future<VerifiedProfileSummary> updateProfile({
    required String authToken,
    String? accountFullName,
    Map<String, String> fields = const {},
  }) async {
    final json = await _sendJson(
      method: 'PUT',
      path: '/api/profile',
      body: {
        if (accountFullName != null) 'account_full_name': accountFullName,
        'fields': fields,
      },
      authToken: authToken,
    );
    final profileJson = json['profile'];
    if (profileJson is Map<String, dynamic>) {
      return VerifiedProfileSummary.fromJson(profileJson);
    }
    return getProfile(authToken: authToken);
  }

  Future<List<Map<String, dynamic>>> listApplications({
    required String authToken,
  }) async {
    final json = await _getJson('/api/applications', authToken: authToken);
    final raw = json['applications'];
    if (raw is List) {
      return raw.whereType<Map<String, dynamic>>().toList(growable: false);
    }
    return const <Map<String, dynamic>>[];
  }

  Future<List<Map<String, dynamic>>> listPortalReceipts({
    required String authToken,
  }) async {
    final json = await _getJson('/api/portal-receipts', authToken: authToken);
    final raw = json['receipts'];
    if (raw is List) {
      return raw.whereType<Map<String, dynamic>>().toList(growable: false);
    }
    return const <Map<String, dynamic>>[];
  }

  Future<File> downloadPortalReceiptPdf({
    required String authToken,
    required String receiptId,
  }) async {
    final res = await downloadPortalReceiptToPhone(
      authToken: authToken,
      receiptId: receiptId,
    );
    return res.tempFile;
  }

  Future<SavedPdfResult> downloadPortalReceiptToPhone({
    required String authToken,
    required String receiptId,
  }) async {
    final fileName = '${receiptId}_acknowledgement.pdf';
    if (kIsWeb) {
      final resp = await webFetch(
        method: 'GET',
        url: '$_httpBaseUrl/api/portal-receipts/$receiptId/download',
        headers: <String, String>{'Authorization': 'Bearer $authToken'},
        timeout: const Duration(seconds: 20),
      );
      if (resp.statusCode != 200) {
        throw StateError('Receipt download failed (${resp.statusCode}).');
      }
      return savePdfBytesToPhoneDownloads(
        bytes: resp.bodyBytes,
        fileName: fileName,
      );
    }
    final client = _clientFactory();
    try {
      final uri = Uri.parse(
        '$_httpBaseUrl/api/portal-receipts/$receiptId/download',
      );
      final req = await client.getUrl(uri);
      req.headers.set('Authorization', 'Bearer $authToken');
      final resp = await req.close().timeout(const Duration(seconds: 20));
      if (resp.statusCode != 200) {
        throw StateError('Receipt download failed (${resp.statusCode}).');
      }
      final bytes = await resp.fold<List<int>>(
        <int>[],
        (acc, chunk) => acc..addAll(chunk),
      );
      final fileName = '${receiptId}_acknowledgement.pdf';
      final out = File(
        '${Directory.systemTemp.path}${Platform.pathSeparator}$fileName',
      );
      await out.writeAsBytes(bytes, flush: true);
      return savePdfBytesToPhoneDownloads(
        bytes: bytes,
        fileName: fileName,
        tempFile: out,
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<Map<String, dynamic>> _getJson(
    String path, {
    required String authToken,
  }) async {
    if (kIsWeb) {
      final resp = await webFetch(
        method: 'GET',
        url: '$_httpBaseUrl$path',
        headers: <String, String>{'Authorization': 'Bearer $authToken'},
        timeout: const Duration(seconds: 15),
      );
      final bodyText = utf8.decode(resp.bodyBytes);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return jsonDecode(bodyText) as Map<String, dynamic>;
    }
    final client = _clientFactory()
      ..connectionTimeout = const Duration(seconds: 6);
    try {
      final uri = Uri.parse('$_httpBaseUrl$path');
      final req = await client.getUrl(uri).timeout(const Duration(seconds: 6));
      req.headers.set('Authorization', 'Bearer $authToken');
      final resp = await req.close().timeout(const Duration(seconds: 15));
      final bodyText = await utf8.decodeStream(resp);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return jsonDecode(bodyText) as Map<String, dynamic>;
    } on SocketException {
      throw StateError(
        'Cannot reach ActionVani backend at $_httpBaseUrl. Check Backend Configure.',
      );
    } on TimeoutException {
      throw StateError(
        'Connection to ActionVani backend at $_httpBaseUrl timed out.',
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<Map<String, dynamic>> _postJson(
    String path, {
    required Map<String, dynamic> body,
    String? authToken,
  }) {
    return _sendJson(
      method: 'POST',
      path: path,
      body: body,
      authToken: authToken,
    );
  }

  Future<Map<String, dynamic>> _sendJson({
    required String method,
    required String path,
    Map<String, dynamic>? body,
    String? authToken,
  }) async {
    if (kIsWeb) {
      final headers = <String, String>{
        'Content-Type': 'application/json; charset=utf-8',
      };
      if (authToken != null && authToken.isNotEmpty) {
        headers['Authorization'] = 'Bearer $authToken';
      }
      final resp = await webFetch(
        method: method,
        url: '$_httpBaseUrl$path',
        headers: headers,
        bodyBytes: body != null ? Uint8List.fromList(utf8.encode(jsonEncode(body))) : null,
        timeout: const Duration(seconds: 15),
      );
      final bodyText = utf8.decode(resp.bodyBytes);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return jsonDecode(bodyText) as Map<String, dynamic>;
    }
    final client = _clientFactory()
      ..connectionTimeout = const Duration(seconds: 6);
    try {
      final uri = Uri.parse('$_httpBaseUrl$path');
      final req = await client
          .openUrl(method, uri)
          .timeout(const Duration(seconds: 6));
      req.headers.set('Content-Type', 'application/json; charset=utf-8');
      if (authToken != null && authToken.isNotEmpty) {
        req.headers.set('Authorization', 'Bearer $authToken');
      }
      if (body != null) {
        req.add(utf8.encode(jsonEncode(body)));
      }
      final resp = await req.close().timeout(const Duration(seconds: 15));
      final bodyText = await utf8.decodeStream(resp);
      if (resp.statusCode != 200) {
        throw StateError(_extractError(bodyText, resp.statusCode));
      }
      return jsonDecode(bodyText) as Map<String, dynamic>;
    } on SocketException {
      throw StateError(
        'Cannot reach ActionVani backend at $_httpBaseUrl. Check Backend Configure.',
      );
    } on TimeoutException {
      throw StateError(
        'Connection to ActionVani backend at $_httpBaseUrl timed out.',
      );
    } finally {
      client.close(force: true);
    }
  }

  String _extractError(String bodyText, int statusCode) {
    try {
      final parsed = jsonDecode(bodyText);
      if (parsed is Map && parsed['detail'] != null) {
        return SensitiveInput.sanitizeDisplayText(parsed['detail'].toString());
      }
    } catch (_) {}
    return 'Request failed ($statusCode).';
  }
}
