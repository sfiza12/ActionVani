import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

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
}) async {
  final jsHeaders = web.Headers();
  if (headers != null) {
    headers.forEach((k, v) => jsHeaders.append(k, v));
  }
  final init = web.RequestInit(
    method: method,
    headers: jsHeaders,
    body: bodyBytes != null ? bodyBytes.toJS : null,
  );
  final resp = await web.window.fetch(url.toJS, init).toDart.timeout(timeout);
  final buf = await resp.arrayBuffer().toDart.timeout(timeout);
  final bytes = buf.toDart.asUint8List();
  return WebHttpResponse(statusCode: resp.status, bodyBytes: bytes);
}

Future<List<WebPickedFile>> webPickFiles({required bool multiple}) async {
  final completer = Completer<List<WebPickedFile>>();
  final input = web.HTMLInputElement()
    ..type = 'file'
    ..accept = '.pdf,.jpg,.jpeg,.png,.webp,.bmp,.tiff'
    ..multiple = multiple;

  void onChange(web.Event _) async {
    final files = input.files;
    if (files == null || files.length == 0) {
      if (!completer.isCompleted) completer.complete(const <WebPickedFile>[]);
      return;
    }
    final out = <WebPickedFile>[];
    for (var i = 0; i < files.length; i++) {
      final f = files.item(i);
      if (f == null) continue;
      final buf = await f.arrayBuffer().toDart;
      out.add(
        WebPickedFile(
          name: f.name,
          size: f.size,
          mimeType: f.type.isNotEmpty ? f.type : 'application/octet-stream',
          bytes: buf.toDart.asUint8List(),
        ),
      );
    }
    if (!completer.isCompleted) completer.complete(out);
  }

  input.onChange.listen(onChange);
  input.click();
  return completer.future.timeout(
    const Duration(minutes: 2),
    onTimeout: () => const <WebPickedFile>[],
  );
}

void webDownloadBlob({
  required Uint8List bytes,
  required String fileName,
  String mimeType = 'application/pdf',
}) {
  final blob = web.Blob(<JSAny>[bytes.toJS].toJS, web.BlobPropertyBag(type: mimeType));
  final url = web.URL.createObjectURL(blob);
  final anchor = web.HTMLAnchorElement()
    ..href = url
    ..download = fileName
    ..style.display = 'none';
  web.document.body?.append(anchor);
  anchor.click();
  anchor.remove();
  web.URL.revokeObjectURL(url);
}

void webSpeak(String text, {String languageCode = 'en-IN'}) {
  try {
    final synth = web.window.speechSynthesis;
    synth.cancel();
    final utter = web.SpeechSynthesisUtterance(text)..lang = languageCode;
    synth.speak(utter);
  } catch (_) {}
}

void webStopSpeak() {
  try {
    web.window.speechSynthesis.cancel();
  } catch (_) {}
}

web.MediaRecorder? _activeRecorder;
web.MediaStream? _activeStream;
final List<web.Blob> _recordedChunks = <web.Blob>[];

Future<bool> webStartAudioRecording() async {
  try {
    _recordedChunks.clear();
    final stream = await web.window.navigator.mediaDevices
        .getUserMedia(web.MediaStreamConstraints(audio: true.toJS))
        .toDart;
    _activeStream = stream;
    final recorder = web.MediaRecorder(stream);
    recorder.ondataavailable = ((web.BlobEvent e) {
      if (e.data.size > 0) {
        _recordedChunks.add(e.data);
      }
    }).toJS;
    _activeRecorder = recorder;
    recorder.start();
    return true;
  } catch (_) {
    return false;
  }
}

Future<Uint8List?> webStopAudioRecording() async {
  final recorder = _activeRecorder;
  final stream = _activeStream;
  _activeRecorder = null;
  _activeStream = null;
  if (recorder == null) return null;

  final completer = Completer<Uint8List?>();
  recorder.onstop = ((web.Event _) async {
    try {
      if (_recordedChunks.isEmpty) {
        completer.complete(null);
        return;
      }
      final blob = web.Blob(
        _recordedChunks.map((b) => b as JSAny).toList().toJS,
        web.BlobPropertyBag(type: recorder.mimeType.isNotEmpty ? recorder.mimeType : 'audio/webm'),
      );
      final buf = await blob.arrayBuffer().toDart;
      completer.complete(buf.toDart.asUint8List());
    } catch (_) {
      completer.complete(null);
    } finally {
      if (stream != null) {
        final tracks = stream.getTracks().toDart;
        for (final t in tracks) {
          t.stop();
        }
      }
    }
  }).toJS;

  recorder.stop();
  return completer.future.timeout(const Duration(seconds: 5), onTimeout: () => null);
}
