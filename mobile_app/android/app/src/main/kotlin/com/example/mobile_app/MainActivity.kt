package com.example.mobile_app

import android.Manifest
import android.app.Activity
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.speech.tts.TextToSpeech
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream
import java.util.Locale

class MainActivity : FlutterFragmentActivity() {
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var recorder: MediaRecorder? = null
    private var mediaPlayer: MediaPlayer? = null
    private var currentRecordingPath: String? = null
    private var pendingPermissionResult: MethodChannel.Result? = null
    private var pendingDocumentResult: MethodChannel.Result? = null
    private var pendingDocumentMulti: Boolean = false
    private var pendingCameraResult: MethodChannel.Result? = null

    companion object {
        private const val REQ_RECORD_AUDIO = 1001
        private const val REQ_PICK_DOCUMENT = 1002
        private const val REQ_CAPTURE_PHOTO = 1003
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        tts = TextToSpeech(this) { status ->
            ttsReady = (status == TextToSpeech.SUCCESS)
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "actionvani/tts"
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "speak" -> {
                    val text = call.argument<String>("text") ?: ""
                    val lang = call.argument<String>("language") ?: "en"
                    if (!ttsReady || text.isBlank()) {
                        result.success(false)
                    } else {
                        val locale = when (lang) {
                            "hi" -> Locale("hi", "IN")
                            "kn" -> Locale("kn", "IN")
                            else -> Locale("en", "IN")
                        }
                        val langResult = tts?.setLanguage(locale) ?: TextToSpeech.LANG_NOT_SUPPORTED
                        if (langResult == TextToSpeech.LANG_MISSING_DATA ||
                            langResult == TextToSpeech.LANG_NOT_SUPPORTED
                        ) {
                            result.success(false)
                        } else {
                            val code = tts?.speak(
                                text,
                                TextToSpeech.QUEUE_FLUSH,
                                null,
                                "actionvani_utterance"
                            )
                            result.success(code == TextToSpeech.SUCCESS)
                        }
                    }
                }
                "checkLanguageAvailability" -> {
                    val lang = call.argument<String>("language") ?: "en"
                    if (!ttsReady) {
                        result.success(false)
                    } else {
                        val locale = when (lang) {
                            "hi" -> Locale("hi", "IN")
                            "kn" -> Locale("kn", "IN")
                            else -> Locale("en", "IN")
                        }
                        val avail = tts?.isLanguageAvailable(locale) ?: TextToSpeech.LANG_NOT_SUPPORTED
                        result.success(
                            avail != TextToSpeech.LANG_MISSING_DATA &&
                                avail != TextToSpeech.LANG_NOT_SUPPORTED
                        )
                    }
                }
                "stop" -> {
                    tts?.stop()
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "actionvani/audio"
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "hasPermission" -> {
                    val granted = ContextCompat.checkSelfPermission(
                        this,
                        Manifest.permission.RECORD_AUDIO
                    ) == PackageManager.PERMISSION_GRANTED
                    result.success(granted)
                }
                "requestPermission" -> {
                    val granted = ContextCompat.checkSelfPermission(
                        this,
                        Manifest.permission.RECORD_AUDIO
                    ) == PackageManager.PERMISSION_GRANTED
                    if (granted) {
                        result.success(true)
                    } else {
                        pendingPermissionResult = result
                        ActivityCompat.requestPermissions(
                            this,
                            arrayOf(Manifest.permission.RECORD_AUDIO),
                            REQ_RECORD_AUDIO
                        )
                    }
                }
                "startRecording" -> {
                    try {
                        val outFile = File(cacheDir, "actionvani_voice_${System.currentTimeMillis()}.m4a")
                        val mr = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                            MediaRecorder(this)
                        } else {
                            @Suppress("DEPRECATION")
                            MediaRecorder()
                        }
                        mr.setAudioSource(MediaRecorder.AudioSource.MIC)
                        mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                        mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                        mr.setAudioSamplingRate(16000)
                        mr.setOutputFile(outFile.absolutePath)
                        mr.prepare()
                        mr.start()
                        recorder = mr
                        currentRecordingPath = outFile.absolutePath
                        result.success(outFile.absolutePath)
                    } catch (e: Exception) {
                        result.error("RECORD_START_FAILED", "Could not start recording.", null)
                    }
                }
                "stopRecording" -> {
                    try {
                        recorder?.apply {
                            stop()
                            release()
                        }
                        recorder = null
                        val path = currentRecordingPath
                        currentRecordingPath = null
                        result.success(path)
                    } catch (e: Exception) {
                        recorder?.release()
                        recorder = null
                        result.error("RECORD_STOP_FAILED", "Could not stop recording.", null)
                    }
                }
                "playAudio" -> {
                    val path = call.argument<String>("path")
                    if (path.isNullOrBlank() || !File(path).exists()) {
                        result.success(false)
                    } else {
                        try {
                            mediaPlayer?.release()
                            val mp = MediaPlayer()
                            mp.setDataSource(path)
                            mp.setOnCompletionListener {
                                it.release()
                                if (mediaPlayer === it) mediaPlayer = null
                            }
                            mp.prepare()
                            mp.start()
                            mediaPlayer = mp
                            result.success(true)
                        } catch (e: Exception) {
                            result.success(false)
                        }
                    }
                }
                "stopPlayback" -> {
                    try {
                        mediaPlayer?.stop()
                    } catch (_: Exception) {
                    }
                    mediaPlayer?.release()
                    mediaPlayer = null
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "actionvani/documents"
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "pickDocument", "pickDocuments" -> {
                    if (pendingDocumentResult != null) {
                        result.error("BUSY", "Document picker already open.", null)
                        return@setMethodCallHandler
                    }
                    pendingDocumentMulti = (call.method == "pickDocuments")
                    pendingDocumentResult = result
                    val intent = Intent(Intent.ACTION_GET_CONTENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "*/*"
                        putExtra(Intent.EXTRA_ALLOW_MULTIPLE, pendingDocumentMulti)
                        putExtra(
                            Intent.EXTRA_MIME_TYPES,
                            arrayOf(
                                "application/pdf",
                                "image/jpeg",
                                "image/png",
                                "image/webp",
                                "image/bmp",
                                "image/tiff"
                            )
                        )
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    val chooser = Intent.createChooser(intent, "Select Document")
                    startActivityForResult(chooser, REQ_PICK_DOCUMENT)
                }
                "capturePhoto" -> {
                    if (pendingCameraResult != null) {
                        result.error("BUSY", "Camera already open.", null)
                        return@setMethodCallHandler
                    }
                    val intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
                    if (intent.resolveActivity(packageManager) == null) {
                        result.success(null)
                        return@setMethodCallHandler
                    }
                    pendingCameraResult = result
                    startActivityForResult(intent, REQ_CAPTURE_PHOTO)
                }
                "savePdfToDownloads" -> {
                    val rawBytes = call.argument<ByteArray>("bytes")
                    val rawName = call.argument<String>("fileName") ?: "actionvani_document.pdf"
                    val safeName = rawName.replace(Regex("[^A-Za-z0-9._-]"), "_")
                    val finalName = if (safeName.lowercase().endsWith(".pdf")) safeName else "$safeName.pdf"
                    if (rawBytes == null || rawBytes.isEmpty()) {
                        result.error("INVALID_ARGS", "PDF bytes are required.", null)
                        return@setMethodCallHandler
                    }
                    try {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            val values = ContentValues().apply {
                                put(MediaStore.Downloads.DISPLAY_NAME, finalName)
                                put(MediaStore.Downloads.MIME_TYPE, "application/pdf")
                                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                                put(MediaStore.Downloads.IS_PENDING, 1)
                            }
                            val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                            val itemUri = contentResolver.insert(collection, values)
                                ?: throw IllegalStateException("Failed to create MediaStore download entry.")
                            contentResolver.openOutputStream(itemUri)?.use { os ->
                                os.write(rawBytes)
                                os.flush()
                            } ?: throw IllegalStateException("Failed to open output stream for PDF.")
                            values.clear()
                            values.put(MediaStore.Downloads.IS_PENDING, 0)
                            contentResolver.update(itemUri, values, null, null)
                            result.success(
                                mapOf(
                                    "uri" to itemUri.toString(),
                                    "displayPath" to "Downloads/$finalName",
                                    "fileName" to finalName
                                )
                            )
                        } else {
                            @Suppress("DEPRECATION")
                            val downloadsDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
                            if (!downloadsDir.exists()) downloadsDir.mkdirs()
                            val outFile = File(downloadsDir, finalName)
                            FileOutputStream(outFile).use { os ->
                                os.write(rawBytes)
                                os.flush()
                            }
                            result.success(
                                mapOf(
                                    "uri" to Uri.fromFile(outFile).toString(),
                                    "displayPath" to outFile.absolutePath,
                                    "fileName" to finalName
                                )
                            )
                        }
                    } catch (e: Exception) {
                        result.error("SAVE_FAILED", e.message ?: "Failed to save PDF.", null)
                    }
                }
                "openPdf" -> {
                    val uriStr = call.argument<String>("uri")
                    if (uriStr.isNullOrBlank()) {
                        result.success(false)
                        return@setMethodCallHandler
                    }
                    try {
                        val intent = Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(Uri.parse(uriStr), "application/pdf")
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(Intent.createChooser(intent, "Open PDF"))
                        result.success(true)
                    } catch (_: Exception) {
                        result.success(false)
                    }
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun copyUriToCache(uri: Uri): Map<String, Any>? {
        val mimeType = contentResolver.getType(uri) ?: "application/octet-stream"
        var displayName = "document_${System.currentTimeMillis()}"
        contentResolver.query(uri, null, null, null, null)?.use { cursor ->
            val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (cursor.moveToFirst() && nameIdx >= 0) {
                displayName = cursor.getString(nameIdx) ?: displayName
            }
        }
        var safeName = displayName.replace(Regex("[^A-Za-z0-9._-]"), "_")
        if (!safeName.contains('.')) {
            val inferredExt = when (mimeType.lowercase()) {
                "application/pdf" -> ".pdf"
                "image/jpeg", "image/jpg" -> ".jpg"
                "image/png" -> ".png"
                "image/webp" -> ".webp"
                "image/bmp" -> ".bmp"
                "image/tiff" -> ".tiff"
                else -> ""
            }
            safeName += inferredExt
        }
        val outFile = File(cacheDir, "av_doc_${System.currentTimeMillis()}_$safeName")
        contentResolver.openInputStream(uri)?.use { input ->
            FileOutputStream(outFile).use { output ->
                input.copyTo(output)
            }
        } ?: return null
        return mapOf(
            "path" to outFile.absolutePath,
            "name" to safeName,
            "size" to outFile.length(),
            "mimeType" to mimeType
        )
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_PICK_DOCUMENT) {
            val cb = pendingDocumentResult
            val multi = pendingDocumentMulti
            pendingDocumentResult = null
            pendingDocumentMulti = false
            if (resultCode == Activity.RESULT_OK && data != null) {
                try {
                    val picked = mutableListOf<Map<String, Any>>()
                    val clip = data.clipData
                    if (clip != null && clip.itemCount > 0) {
                        for (i in 0 until clip.itemCount) {
                            val itemUri = clip.getItemAt(i).uri
                            if (itemUri != null) {
                                copyUriToCache(itemUri)?.let { picked.add(it) }
                            }
                        }
                    } else if (data.data != null) {
                        copyUriToCache(data.data!!)?.let { picked.add(it) }
                    }
                    if (multi) {
                        cb?.success(picked)
                    } else {
                        cb?.success(picked.firstOrNull())
                    }
                } catch (e: Exception) {
                    cb?.error("PICK_FAILED", "Could not read selected document(s).", null)
                }
            } else {
                cb?.success(if (multi) emptyList<Map<String, Any>>() else null)
            }
        } else if (requestCode == REQ_CAPTURE_PHOTO) {
            val cb = pendingCameraResult
            pendingCameraResult = null
            if (resultCode == Activity.RESULT_OK) {
                @Suppress("DEPRECATION")
                val bitmap = data?.extras?.get("data") as? Bitmap
                if (bitmap != null) {
                    try {
                        val name = "camera_${System.currentTimeMillis()}.jpg"
                        val outFile = File(cacheDir, name)
                        FileOutputStream(outFile).use { out ->
                            bitmap.compress(Bitmap.CompressFormat.JPEG, 92, out)
                        }
                        cb?.success(
                            mapOf(
                                "path" to outFile.absolutePath,
                                "name" to name,
                                "size" to outFile.length(),
                                "mimeType" to "image/jpeg"
                            )
                        )
                    } catch (e: Exception) {
                        cb?.error("CAPTURE_FAILED", "Could not save captured photo.", null)
                    }
                } else {
                    cb?.success(null)
                }
            } else {
                cb?.success(null)
            }
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_RECORD_AUDIO) {
            val granted = grantResults.isNotEmpty() &&
                grantResults[0] == PackageManager.PERMISSION_GRANTED
            pendingPermissionResult?.success(granted)
            pendingPermissionResult = null
        }
    }

    override fun onDestroy() {
        recorder?.release()
        recorder = null
        mediaPlayer?.release()
        mediaPlayer = null
        tts?.stop()
        tts?.shutdown()
        tts = null
        super.onDestroy()
    }
}
