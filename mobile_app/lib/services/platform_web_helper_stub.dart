import 'dart:typed_data';

class WebPickedFile {
  const WebPickedFile({
    required this.name,
    required this.size,
    required this.mimeType,
    required this.bytes,
  });

  final String name;
  final int size;
  final String mimeType;
  final Uint8List bytes;
}

class WebHttpResponse {
  const WebHttpResponse({
    required this.statusCode,
    required this.bodyBytes,
  });

  final int statusCode;
  final Uint8List bodyBytes;
}

Future<WebHttpResponse> webFetch({
  required String method,
  required String url,
  Map<String, String>? headers,
  Uint8List? bodyBytes,
  Duration timeout = const Duration(seconds: 25),
}) {
  throw UnsupportedError('webFetch is only supported on Flutter Web.');
}

Future<List<WebPickedFile>> webPickFiles({required bool multiple}) async {
  return const <WebPickedFile>[];
}

void webDownloadBlob({
  required Uint8List bytes,
  required String fileName,
  String mimeType = 'application/pdf',
}) {}

void webSpeak(String text, {String languageCode = 'en-IN'}) {}

void webStopSpeak() {}

Future<bool> webStartAudioRecording() async => false;

Future<Uint8List?> webStopAudioRecording() async => null;
