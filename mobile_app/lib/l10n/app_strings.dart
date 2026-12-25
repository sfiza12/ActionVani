import 'package:flutter/widgets.dart';

import '../main.dart';
import '../services/language_service.dart';

/// Centralized runtime localization strings for English (en), Hindi (hi), and Kannada (kn).
class AppStrings {
  final AppLanguage language;

  const AppStrings(this.language);

  static AppStrings of(BuildContext context) {
    final lang =
        ActionVaniSessionScope.maybeLanguageServiceOf(context)?.current ??
        AppLanguage.english;
    return AppStrings(lang);
  }

  String tr(String key) {
    final map = _strings[key];
    if (map == null) return key;
    return map[language.code] ?? map['en'] ?? key;
  }

  // Common navigation & screen titles
  String get navChat => tr('nav_chat');
  String get navDocuments => tr('nav_documents');
  String get navActivity => tr('nav_activity');
  String get navProfile => tr('nav_profile');

  // Auth
  String get loginTitle => tr('login_title');
  String get signupTitle => tr('signup_title');
  String get createAccount => tr('create_account');
  String get emailLabel => tr('email_label');
  String get passwordLabel => tr('password_label');

  // Home & Conversation
  String get tapToSpeak => tr('tap_to_speak');
  String get listening => tr('listening');
  String get processing => tr('processing');
  String get composerHint => tr('composer_hint');
  String get connected => tr('connected');
  String get disconnected => tr('disconnected');
  String get connecting => tr('connecting');

  // Documents & Profile
  String get docVaultTitle => tr('doc_vault_title');
  String get uploadDocsHeading => tr('upload_docs_heading');
  String get selectDocuments => tr('select_documents');
  String get verifiedProfileTitle => tr('verified_profile_title');
  String get personalInfoTitle => tr('personal_info_title');
  String get languageTitle => tr('language_title');
  String get logoutLabel => tr('logout_label');

  // Tracking & Receipts
  String get appStatusTitle => tr('app_status_title');
  String get receiptsTitle => tr('receipts_title');
  String get noReceiptsYet => tr('no_receipts_yet');
  String get ttsPackMissing => tr('tts_pack_missing');

  static const Map<String, Map<String, String>> _strings = {
    'nav_chat': {'en': 'Chat', 'hi': 'चैट', 'kn': 'ಚಾಟ್'},
    'nav_documents': {'en': 'Documents', 'hi': 'दस्तावेज़', 'kn': 'ದಾಖಲೆಗಳು'},
    'nav_activity': {'en': 'Activity', 'hi': 'गतिविधि', 'kn': 'ಚಟುವಟಿಕೆ'},
    'nav_profile': {'en': 'Profile', 'hi': 'प्रोफ़ाइल', 'kn': 'ಪ್ರೊಫೈಲ್'},
    'login_title': {'en': 'Login', 'hi': 'लॉगिन', 'kn': 'ಲಾಗಿನ್'},
    'signup_title': {
      'en': 'Create Account',
      'hi': 'खाता बनाएं',
      'kn': 'ಖಾತೆ ರಚಿಸಿ',
    },
    'create_account': {
      'en': 'Create account',
      'hi': 'खाता बनाएं',
      'kn': 'ಖಾತೆ ರಚಿಸಿ',
    },
    'email_label': {'en': 'Email', 'hi': 'ईमेल', 'kn': 'ಇಮೇಲ್'},
    'password_label': {'en': 'Password', 'hi': 'पासवर्ड', 'kn': 'ಪಾಸ್‌ವರ್ಡ್'},
    'tap_to_speak': {
      'en': 'Tap to speak in your language',
      'hi': 'अपनी भाषा में बोलने के लिए टैप करें',
      'kn': 'ನಿಮ್ಮ ಭಾಷೆಯಲ್ಲಿ ಮಾತನಾಡಲು ಟ್ಯಾಪ್ ಮಾಡಿ',
    },
    'listening': {
      'en': 'Listening...',
      'hi': 'सुन रहा हूँ...',
      'kn': 'ಆಲಿಸುತ್ತಿದ್ದೇನೆ...',
    },
    'processing': {
      'en': 'Processing...',
      'hi': 'प्रक्रिया जारी है...',
      'kn': 'ಪ್ರಕ್ರಿಯೆ ನಡೆಯುತ್ತಿದೆ...',
    },
    'composer_hint': {
      'en': 'Speak or type your request...',
      'hi': 'अपना अनुरोध बोलें या लिखें...',
      'kn': 'ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಮಾತನಾಡಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ...',
    },
    'connected': {'en': 'Connected', 'hi': 'कनेक्टेड', 'kn': 'ಸಂಪರ್ಕಗೊಂಡಿದೆ'},
    'disconnected': {
      'en': 'Disconnected',
      'hi': 'डिस्कनेक्टेड',
      'kn': 'ಸಂಪರ್ಕ ಕಡಿತಗೊಂಡಿದೆ',
    },
    'connecting': {
      'en': 'Connecting...',
      'hi': 'कनेक्ट हो रहा है...',
      'kn': 'ಸಂಪರ್ಕಿಸಲಾಗುತ್ತಿದೆ...',
    },
    'doc_vault_title': {
      'en': 'Document Profile & Verification',
      'hi': 'दस्तावेज़ प्रोफ़ाइल और सत्यापन',
      'kn': 'ದಾಖಲೆ ಪ್ರೊಫೈಲ್ ಮತ್ತು ಪರಿಶೀಲನೆ',
    },
    'upload_docs_heading': {
      'en': 'Upload Supporting Documents',
      'hi': 'सहायक दस्तावेज़ अपलोड करें',
      'kn': 'ಪೋಷಕ ದಾಖಲೆಗಳನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ',
    },
    'select_documents': {
      'en': 'Select Documents',
      'hi': 'दस्तावेज़ चुनें',
      'kn': 'ದಾಖಲೆಗಳನ್ನು ಆಯ್ಕೆಮಾಡಿ',
    },
    'verified_profile_title': {
      'en': 'Verified Applicant Profile',
      'hi': 'सत्यापित आवेदक प्रोफ़ाइल',
      'kn': 'ಪರಿಶೀಲಿಸಿದ ಅರ್ಜಿದಾರರ ಪ್ರೊಫೈಲ್',
    },
    'personal_info_title': {
      'en': 'Personal Information',
      'hi': 'व्यक्तिगत जानकारी',
      'kn': 'ವೈಯಕ್ತಿಕ ಮಾಹಿತಿ',
    },
    'language_title': {'en': 'Language', 'hi': 'भाषा', 'kn': 'ಭಾಷೆ'},
    'logout_label': {'en': 'Logout', 'hi': 'लॉगआउट', 'kn': 'ಲಾಗ್ ಔಟ್'},
    'app_status_title': {
      'en': 'Application Status',
      'hi': 'आवेदन की स्थिति',
      'kn': 'ಅರ್ಜಿಯ ಸ್ಥಿತಿ',
    },
    'receipts_title': {
      'en': 'My Receipts',
      'hi': 'मेरी रसीदें',
      'kn': 'ನನ್ನ ರಸೀದಿಗಳು',
    },
    'no_receipts_yet': {
      'en': 'No receipts yet',
      'hi': 'अभी कोई रसीद नहीं है',
      'kn': 'ಇನ್ನೂ ಯಾವುದೇ ರಸೀದಿಗಳಿಲ್ಲ',
    },
    'tts_pack_missing': {
      'en': 'Device voice pack unavailable for selected language; showing text response.',
      'hi': 'चयनित भाषा का वॉइस पैक उपलब्ध नहीं है; उत्तर पाठ में दिखाया जा रहा है।',
      'kn': 'ಆಯ್ಕೆಮಾಡಿದ ಭಾಷೆಗೆ ಧ್ವನಿ ಪ್ಯಾಕ್ ಲಭ್ಯವಿಲ್ಲ; ಪಠ್ಯ ಉತ್ತರವನ್ನು ತೋರಿಸಲಾಗುತ್ತಿದೆ.',
    },
  };
}
