"""
ActionVani – Multilingual Intent Dataset Builder.

Generates balanced train, validation, and test datasets across:
  - 6 agreed intent categories:
      1. scholarship_application
      2. application_status
      3. document_assistance
      4. eshram_registration
      5. general_government_service
      6. unknown
  - 5 linguistic variations:
      1. English (en)
      2. Hindi in Devanagari (hi)
      3. Hinglish (hi_roman)
      4. Kannada in Kannada script (kn)
      5. Kannada transliterated in Latin (kn_roman)
      6. Noisy ASR transcriptions (noisy_asr)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "datasets" / "evaluation" / "intent"


TRAIN_DATA = [
    # ---------------- scholarship_application ----------------
    {"text": "I want to apply for a post-matric scholarship.", "intent": "scholarship_application", "language": "en", "target_scheme": "ssp"},
    {"text": "Please help me fill the state scholarship application.", "intent": "scholarship_application", "language": "en", "target_scheme": "ssp"},
    {"text": "I am a college student looking to apply for financial scholarship aid.", "intent": "scholarship_application", "language": "en", "target_scheme": None},
    {"text": "How can I register for the National Scholarship Portal?", "intent": "scholarship_application", "language": "en", "target_scheme": "nsp"},
    {"text": "मुझे पोस्ट-मैट्रिक छात्रवृत्ति के लिए आवेदन करना है।", "intent": "scholarship_application", "language": "hi", "target_scheme": None},
    {"text": "छात्रवृत्ति योजना में नया पंजीकरण कैसे करें?", "intent": "scholarship_application", "language": "hi", "target_scheme": None},
    {"text": "कॉलेज की पढ़ाई के लिए सरकारी वजीफे का फॉर्म भरना है।", "intent": "scholarship_application", "language": "hi", "target_scheme": None},
    {"text": "Mujhe scholarship ka form bharna hai college ke liye.", "intent": "scholarship_application", "language": "hi_roman", "target_scheme": None},
    {"text": "Post matric scholarship apply karna chahta hu SSP portal par.", "intent": "scholarship_application", "language": "hi_roman", "target_scheme": "ssp"},
    {"text": "Vidyarthi vetan ke liye online registration kaise hoga?", "intent": "scholarship_application", "language": "hi_roman", "target_scheme": None},
    {"text": "ನನಗೆ ಮೆಟ್ರಿಕ್ ನಂತರದ ವಿದ್ಯಾರ್ಥಿವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಕು.", "intent": "scholarship_application", "language": "kn", "target_scheme": None},
    {"text": "ಸರ್ಕಾರಿ ಸ್ಕಾಲರ್‌ಶಿಪ್ ಪಡೆಯಲು ನೋಂದಣಿ ಹೇಗೆ ಮಾಡುವುದು?", "intent": "scholarship_application", "language": "kn", "target_scheme": None},
    {"text": "ಕಾಲೇಜು ವ್ಯಾಸಂಗಕ್ಕಾಗಿ ವಿದ್ಯಾರ್ಥಿ ಸಹಾಯಧನಕ್ಕೆ ಅರ್ಜಿ ಹಾಕಿ.", "intent": "scholarship_application", "language": "kn", "target_scheme": None},
    {"text": "Nanage SSP scholarship ge apply madbeku.", "intent": "scholarship_application", "language": "kn_roman", "target_scheme": "ssp"},
    {"text": "College student scholarship form fill madoke help madi.", "intent": "scholarship_application", "language": "kn_roman", "target_scheme": None},
    {"text": "Sarkari vidyarthivetana registration open aagidiya?", "intent": "scholarship_application", "language": "kn_roman", "target_scheme": None},
    {"text": "मुजे सरकारी चात्र विट्ति के लिए आवेदन करना है", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": None},
    {"text": "ನಾನು ಸರ್ಕಾರಿ ವಿದ್ಯಾರ್ಥಿ ವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಕು ದಯವಿಟ್ಟು", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": None},
    {"text": "I want to apply scholarship NSP online form", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": "nsp"},
    {"text": "Scholarship portal ssp application fresh candidate", "intent": "scholarship_application", "language": "en", "target_scheme": "ssp"},

    # ---------------- application_status ----------------
    {"text": "Can you check the current status of my scholarship application?", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Has my application been approved or rejected by the department?", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Where is my submitted application right now?", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Track application progress with my reference number.", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "मेरे आवेदन की स्थिति क्या है, कृपया जांचें।", "intent": "application_status", "language": "hi", "target_scheme": None},
    {"text": "क्या मेरा फॉर्म स्वीकृत हुआ या अभी लंबित है?", "intent": "application_status", "language": "hi", "target_scheme": None},
    {"text": "आवेदन का स्टेटस कैसे चेक कर सकते हैं?", "intent": "application_status", "language": "hi", "target_scheme": None},
    {"text": "Mera application approve hua ya reject, status batao.", "intent": "application_status", "language": "hi_roman", "target_scheme": None},
    {"text": "Status check karna hai SSP application reference number se.", "intent": "application_status", "language": "hi_roman", "target_scheme": "ssp"},
    {"text": "Kya scholarship ka paisa account me transfer ho gaya?", "intent": "application_status", "language": "hi_roman", "target_scheme": None},
    {"text": "ನನ್ನ ಅರ್ಜಿಯ ಪ್ರಸ್ತುತ ಸ್ಥಿತಿಯನ್ನು ತಿಳಿಸಿ.", "intent": "application_status", "language": "kn", "target_scheme": None},
    {"text": "ಅಪ್ಲಿಕೇಶನ್ ಮಂಜೂರಾಗಿದೆಯೇ ಅಥವಾ ಬಾಕಿ ಉಳಿದಿದೆಯೇ?", "intent": "application_status", "language": "kn", "target_scheme": None},
    {"text": "ಅರ್ಜಿ ಸಂಖ್ಯೆ ಬಳಸಿ ಪ್ರಗತಿಯನ್ನು ಟ್ರ್ಯಾಕ್ ಮಾಡಿ.", "intent": "application_status", "language": "kn", "target_scheme": None},
    {"text": "Nanna application status check madbeku.", "intent": "application_status", "language": "kn_roman", "target_scheme": None},
    {"text": "Form approve aagidya ilva status heli.", "intent": "application_status", "language": "kn_roman", "target_scheme": None},
    {"text": "Reference number use maadi progress track maadi.", "intent": "application_status", "language": "kn_roman", "target_scheme": None},
    {"text": "mera aavedan sthiti track karo pending status", "intent": "application_status", "language": "noisy_asr", "target_scheme": None},
    {"text": "nanna arji status gothagbeku ssp check", "intent": "application_status", "language": "noisy_asr", "target_scheme": "ssp"},
    {"text": "Check status pending verification at taluk office", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Did my scholarship payment get processed yet?", "intent": "application_status", "language": "en", "target_scheme": None},

    # ---------------- document_assistance ----------------
    {"text": "Which documents do I need to upload for this service?", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "I need help scanning and uploading my income certificate.", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "What are the required certificates for caste verification?", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "Is Aadhaar card mandatory to attach with this application?", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "मुझे आय प्रमाण पत्र और जाति प्रमाण पत्र अपलोड करने में मदद चाहिए।", "intent": "document_assistance", "language": "hi", "target_scheme": None},
    {"text": "आवेदन के लिए कौन-कौन से दस्तावेज संलग्न करने होंगे?", "intent": "document_assistance", "language": "hi", "target_scheme": None},
    {"text": "आधार कार्ड और बैंक पासबुक कैसे सबमिट करें?", "intent": "document_assistance", "language": "hi", "target_scheme": None},
    {"text": "Kaun kaun se documents upload karne padenge?", "intent": "document_assistance", "language": "hi_roman", "target_scheme": None},
    {"text": "Income certificate aur caste certificate upload me error aa raha hai.", "intent": "document_assistance", "language": "hi_roman", "target_scheme": None},
    {"text": "Aadhaar card attach karna zaroori hai kya?", "intent": "document_assistance", "language": "hi_roman", "target_scheme": None},
    {"text": "ಯಾವ ದಾಖಲೆಗಳನ್ನು ಮತ್ತು ಪ್ರಮಾಣಪತ್ರಗಳನ್ನು ಅಪ್ಲೋಡ್ ಮಾಡಬೇಕು?", "intent": "document_assistance", "language": "kn", "target_scheme": None},
    {"text": "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ ಮತ್ತು ಜಾತಿ ಪ್ರಮಾಣಪತ್ರ ಅಪ್ಲೋಡ್ ಮಾಡಲು ಸಹಾಯ ಮಾಡಿ.", "intent": "document_assistance", "language": "kn", "target_scheme": None},
    {"text": "ಆಧಾರ್ ಕಾರ್ಡ್ ಪ್ರತಿ ಲಗತ್ತಿಸುವುದು ಕಡ್ಡಾಯವೇ?", "intent": "document_assistance", "language": "kn", "target_scheme": None},
    {"text": "Yava documents upload madbeku heyli.", "intent": "document_assistance", "language": "kn_roman", "target_scheme": None},
    {"text": "Income certificate upload madoke help bekittu.", "intent": "document_assistance", "language": "kn_roman", "target_scheme": None},
    {"text": "Caste certificate matthu marks card attach madodu hege?", "intent": "document_assistance", "language": "kn_roman", "target_scheme": None},
    {"text": "dakhaale upload aadhaar income certificate scan", "intent": "document_assistance", "language": "noisy_asr", "target_scheme": None},
    {"text": "dastaavez scan kripya aadhar upload help", "intent": "document_assistance", "language": "noisy_asr", "target_scheme": None},
    {"text": "Document list required for verification upload format", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "Certificate upload format must be PDF or image?", "intent": "document_assistance", "language": "en", "target_scheme": None},

    # ---------------- eshram_registration ----------------
    {"text": "I want to register on the e-Shram portal as an unorganized worker.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "How do I make a new e-Shram card for labour benefits?", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "Can construction workers register for the eShram scheme here?", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "Apply for unorganized worker labour card on eshram.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "मुझे ई-श्रम पोर्टल पर मजदूर कार्ड के लिए पंजीकरण करना है।", "intent": "eshram_registration", "language": "hi", "target_scheme": "eshram"},
    {"text": "ई श्रम कार्ड कैसे बनाएं असंगठित कामगारों के लिए?", "intent": "eshram_registration", "language": "hi", "target_scheme": "eshram"},
    {"text": "श्रमिक कल्याण योजना और ई-श्रम रजिस्ट्रेशन में मदद करें।", "intent": "eshram_registration", "language": "hi", "target_scheme": "eshram"},
    {"text": "E-shram card ke liye naya registration karna hai.", "intent": "eshram_registration", "language": "hi_roman", "target_scheme": "eshram"},
    {"text": "Majdoor card aur e shram registration kaise hota hai?", "intent": "eshram_registration", "language": "hi_roman", "target_scheme": "eshram"},
    {"text": "Shramik card online apply karne me help kijiye.", "intent": "eshram_registration", "language": "hi_roman", "target_scheme": "eshram"},
    {"text": "ನನಗೆ ಇ-ಶ್ರಮ್ ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಕಾರ್ಮಿಕ ಕಾರ್ಡ್‌ಗಾಗಿ ನೋಂದಣಿ ಮಾಡಬೇಕು.", "intent": "eshram_registration", "language": "kn", "target_scheme": "eshram"},
    {"text": "ಅಸಂಘಟಿತ ಕಾರ್ಮಿಕರ ಇ-ಶ್ರಮ ನೋಂದಣಿ ಹೇಗೆ ಮಾಡುವುದು?", "intent": "eshram_registration", "language": "kn", "target_scheme": "eshram"},
    {"text": "ಇ ಶ್ರಮ್ ಕಾರ್ಡ್ ಮಾಡಿಸಲು ಅರ್ಜಿ ಸಲ್ಲಿಸಿ.", "intent": "eshram_registration", "language": "kn", "target_scheme": "eshram"},
    {"text": "E-shram portal nalli labour card registration madbeku.", "intent": "eshram_registration", "language": "kn_roman", "target_scheme": "eshram"},
    {"text": "Shramik card apply madoke yavdu website?", "intent": "eshram_registration", "language": "kn_roman", "target_scheme": "eshram"},
    {"text": "Unorganized worker e shram card form fill madi.", "intent": "eshram_registration", "language": "kn_roman", "target_scheme": "eshram"},
    {"text": "e shram card registration labour portal asangathit", "intent": "eshram_registration", "language": "noisy_asr", "target_scheme": "eshram"},
    {"text": "i shram kaarmika nondani online portal e-shram", "intent": "eshram_registration", "language": "noisy_asr", "target_scheme": "eshram"},
    {"text": "Register eShram card for agricultural and construction workers", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "Apply for e-shram national database registration", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},

    # ---------------- general_government_service ----------------
    {"text": "I need help with a government portal service.", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "Which public welfare schemes are available for my family?", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "How do I access government citizen services online?", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "I want to apply on the state citizen portal for public benefits.", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "मुझे सरकारी पोर्टल की किसी योजना में आवेदन करना है।", "intent": "general_government_service", "language": "hi", "target_scheme": None},
    {"text": "नागरिक सेवा केंद्र की सुविधाएं ऑनलाइन कैसे पाएं?", "intent": "general_government_service", "language": "hi", "target_scheme": None},
    {"text": "सरकारी कल्याणकारी योजनाओं की जानकारी चाहिए।", "intent": "general_government_service", "language": "hi", "target_scheme": None},
    {"text": "Sarkari portal par citizen service ke liye apply karna hai.", "intent": "general_government_service", "language": "hi_roman", "target_scheme": None},
    {"text": "Government scheme me form bharne me help chahiye.", "intent": "general_government_service", "language": "hi_roman", "target_scheme": None},
    {"text": "Public welfare yojana me registration kaise kare?", "intent": "general_government_service", "language": "hi_roman", "target_scheme": None},
    {"text": "ನನಗೆ ಸರ್ಕಾರಿ ನಾಗರಿಕ ಸೇವೆಗಳ ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಸಹಾಯ ಬೇಕು.", "intent": "general_government_service", "language": "kn", "target_scheme": None},
    {"text": "ಸಾರ್ವಜನಿಕ ಕಲ್ಯಾಣ ಯೋಜನೆಗಳಿಗೆ ಆನ್‌ಲೈನ್‌ ಅರ್ಜಿ ಹಾಕುವುದು ಹೇಗೆ?", "intent": "general_government_service", "language": "kn", "target_scheme": None},
    {"text": "ಸರ್ಕಾರದ ವಿವಿಧ ಸೌಲಭ್ಯಗಳ ಮಾಹಿತಿ ನೀಡಿ.", "intent": "general_government_service", "language": "kn", "target_scheme": None},
    {"text": "Sarkari portal nalli online service apply madbeku.", "intent": "general_government_service", "language": "kn_roman", "target_scheme": None},
    {"text": "Government welfare schemes details beku nange.", "intent": "general_government_service", "language": "kn_roman", "target_scheme": None},
    {"text": "Citizen portal seva online yojana forms.", "intent": "general_government_service", "language": "kn_roman", "target_scheme": None},
    {"text": "sarkari portal seve yojana online aavedan", "intent": "general_government_service", "language": "noisy_asr", "target_scheme": None},
    {"text": "government portal citizen services helpline online", "intent": "general_government_service", "language": "noisy_asr", "target_scheme": None},
    {"text": "Can you guide me on public welfare applications for citizens?", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "Where can I find state government online service forms?", "intent": "general_government_service", "language": "en", "target_scheme": None},

    # ---------------- unknown ----------------
    {"text": "Hello, how are you doing today?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "What is the capital of France?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "Can you order pizza or food for dinner?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "Tell me a joke or a funny story.", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "आज का मौसम कैसा रहेगा, क्या बारिश होगी?", "intent": "unknown", "language": "hi", "target_scheme": None},
    {"text": "नमस्ते, आप कौन हैं और क्या करते हैं?", "intent": "unknown", "language": "hi", "target_scheme": None},
    {"text": "मुझे आज क्रिकेट मैच का स्कोर देखना है।", "intent": "unknown", "language": "hi", "target_scheme": None},
    {"text": "Hello bhai, kya chal raha hai aajkal?", "intent": "unknown", "language": "hi_roman", "target_scheme": None},
    {"text": "Movie ticket booking karni hai weekend par.", "intent": "unknown", "language": "hi_roman", "target_scheme": None},
    {"text": "Phone recharge kaise kare Google Pay se?", "intent": "unknown", "language": "hi_roman", "target_scheme": None},
    {"text": "ಇಂದು ಕ್ರಿಕೆಟ್ ಪಂದ್ಯದ ಸ್ಕೋರ್ ಎಷ್ಟಾಗಿದೆ?", "intent": "unknown", "language": "kn", "target_scheme": None},
    {"text": "ನಮಸ್ಕಾರ, ನೀವು ಹೇಗಿದ್ದೀರಿ ಇವತ್ತು?", "intent": "unknown", "language": "kn", "target_scheme": None},
    {"text": "ನಾಳೆ ಮಳೆ ಬರುತ್ತದೆಯೇ ಅಥವಾ ಬಿಸಿಲು ಇರುತ್ತದೆಯೇ?", "intent": "unknown", "language": "kn", "target_scheme": None},
    {"text": "Hegiddira neevu, coffee aaytha?", "intent": "unknown", "language": "kn_roman", "target_scheme": None},
    {"text": "Nange ond comedy joke heli please.", "intent": "unknown", "language": "kn_roman", "target_scheme": None},
    {"text": "Cinema release dates yavaga ide Bangalore nalli?", "intent": "unknown", "language": "kn_roman", "target_scheme": None},
    {"text": "weather report today rain temperature", "intent": "unknown", "language": "noisy_asr", "target_scheme": None},
    {"text": "namaste namaskara good morning to you", "intent": "unknown", "language": "noisy_asr", "target_scheme": None},
    {"text": "Play latest music videos on YouTube", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "I need some financial assistance right now please", "intent": "unknown", "language": "en", "target_scheme": None},
]


VAL_DATA = [
    # scholarship_application
    {"text": "I am seeking financial aid for university education through scholarships.", "intent": "scholarship_application", "language": "en", "target_scheme": None},
    {"text": "Apply for NSP national merit scholarship scheme.", "intent": "scholarship_application", "language": "en", "target_scheme": "nsp"},
    {"text": "छात्रवृत्ति के लिए नया आवेदन पत्र कैसे भरना है?", "intent": "scholarship_application", "language": "hi", "target_scheme": None},
    {"text": "Mera beta college me hai, scholarship form bharna hai.", "intent": "scholarship_application", "language": "hi_roman", "target_scheme": None},
    {"text": "ನನ್ನ ಮಗನಿಗೆ ಕಾಲೇಜು ಸ್ಕಾಲರ್‌ಶಿಪ್‌ಗೆ ಅರ್ಜಿ ಹಾಕಬೇಕು.", "intent": "scholarship_application", "language": "kn", "target_scheme": None},
    {"text": "SSP portal scholarship open aagidya nodi.", "intent": "scholarship_application", "language": "kn_roman", "target_scheme": "ssp"},
    {"text": "chaatra vritti aavedan college scholarship form", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": None},
    {"text": "Need guidance to register for merit cum means scholarship.", "intent": "scholarship_application", "language": "en", "target_scheme": None},

    # application_status
    {"text": "Check if my application has reached the district officer.", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Track status of my scholarship file.", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "मेरे सबमिट किए गए फॉर्म की वर्तमान स्थिति जांचें।", "intent": "application_status", "language": "hi", "target_scheme": None},
    {"text": "Pichle mahine form bhara tha, abhi kya status hai?", "intent": "application_status", "language": "hi_roman", "target_scheme": None},
    {"text": "ಸಲ್ಲಿಸಿದ ಅರ್ಜಿಯ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ ತಿಳಿಸಿ.", "intent": "application_status", "language": "kn", "target_scheme": None},
    {"text": "Arji submit aagi 15 dina aaythu status heli.", "intent": "application_status", "language": "kn_roman", "target_scheme": None},
    {"text": "application status check track reference code", "intent": "application_status", "language": "noisy_asr", "target_scheme": None},
    {"text": "Has my verification process been completed online?", "intent": "application_status", "language": "en", "target_scheme": None},

    # document_assistance
    {"text": "What certificates must I submit with my submission?", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "How can I attach my caste verification certificate?", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "दस्तावेज़ अपलोड करने के नियम क्या हैं?", "intent": "document_assistance", "language": "hi", "target_scheme": None},
    {"text": "Marksheet aur domicile certificate upload kaise kare?", "intent": "document_assistance", "language": "hi_roman", "target_scheme": None},
    {"text": "ಯಾವ ದಾಖಲೆ ಪತ್ರಗಳನ್ನು ಲಗತ್ತಿಸಬೇಕು ತಿಳಿಸಿ.", "intent": "document_assistance", "language": "kn", "target_scheme": None},
    {"text": "Aadhaar link madoke yav certificate beku?", "intent": "document_assistance", "language": "kn_roman", "target_scheme": None},
    {"text": "upload documents pdf scan error help", "intent": "document_assistance", "language": "noisy_asr", "target_scheme": None},
    {"text": "Can I upload a photo of my ration card instead of scan?", "intent": "document_assistance", "language": "en", "target_scheme": None},

    # eshram_registration
    {"text": "I am a daily wage labourer, how do I apply for eShram card?", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "E-shram registration website assistance required.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "ई-श्रम योजना में असंगठित कामगार कैसे जुड़ सकते हैं?", "intent": "eshram_registration", "language": "hi", "target_scheme": "eshram"},
    {"text": "Dihadi majdoor ke liye e-shram card banwana hai.", "intent": "eshram_registration", "language": "hi_roman", "target_scheme": "eshram"},
    {"text": "ದಿನಗೂಲಿ ನೌಕರರಿಗೆ ಇ-ಶ್ರಮ ಕಾರ್ಡ್ ನೋಂದಣಿ ಹೇಗೆ?", "intent": "eshram_registration", "language": "kn", "target_scheme": "eshram"},
    {"text": "Coolie kelsa madovru e shram card madisbahuda?", "intent": "eshram_registration", "language": "kn_roman", "target_scheme": "eshram"},
    {"text": "e-shramik yojana card application labour", "intent": "eshram_registration", "language": "noisy_asr", "target_scheme": "eshram"},
    {"text": "Register me for national e-shram unorganized labour benefits.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},

    # general_government_service
    {"text": "Where can I view public portals for government services?", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "Help me submit a request on the government department portal.", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "सरकारी सेवा और योजनाओं की सूची कहां मिलेगी?", "intent": "general_government_service", "language": "hi", "target_scheme": None},
    {"text": "State government ki schemes ki jaankari chahiye.", "intent": "general_government_service", "language": "hi_roman", "target_scheme": None},
    {"text": "ಸರ್ಕಾರದ ಯೋಜನೆಗಳ ಪೋರ್ಟಲ್ ಬಗ್ಗೆ ತಿಳಿಸಿ.", "intent": "general_government_service", "language": "kn", "target_scheme": None},
    {"text": "Citizen portal services online access madoke hege?", "intent": "general_government_service", "language": "kn_roman", "target_scheme": None},
    {"text": "sarkari kalyan yojana portal apply help", "intent": "general_government_service", "language": "noisy_asr", "target_scheme": None},
    {"text": "Assist me with general public service registration online.", "intent": "general_government_service", "language": "en", "target_scheme": None},

    # unknown
    {"text": "What is the best route from Bangalore to Mysore?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "Recommend a good smartphone under 20000 rupees.", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "मुझे एक नई कार खरीदनी है, कौन सी अच्छी है?", "intent": "unknown", "language": "hi", "target_scheme": None},
    {"text": "Kal subah 7 baje ka alarm laga do.", "intent": "unknown", "language": "hi_roman", "target_scheme": None},
    {"text": "ಇವತ್ತಿನ ಸುದ್ದಿ ಮುಖ್ಯಾಂಶಗಳು ಏನು?", "intent": "unknown", "language": "kn", "target_scheme": None},
    {"text": "Online shopping nalli discount yavaga baruthe?", "intent": "unknown", "language": "kn_roman", "target_scheme": None},
    {"text": "what is this machine automated speech test", "intent": "unknown", "language": "noisy_asr", "target_scheme": None},
    {"text": "Thank you very much, goodbye.", "intent": "unknown", "language": "en", "target_scheme": None},
]


TEST_DATA = [
    # scholarship_application
    {"text": "I need financial support for my higher studies, please apply for scholarship.", "intent": "scholarship_application", "language": "en", "target_scheme": None},
    {"text": "Register for post-matric Karnataka SSP scholarship scheme.", "intent": "scholarship_application", "language": "en", "target_scheme": "ssp"},
    {"text": "छात्रवृत्ति का ऑनलाइन फॉर्म कैसे भरूं?", "intent": "scholarship_application", "language": "hi", "target_scheme": None},
    {"text": "College fees ke liye sarkari scholarship apply karni hai.", "intent": "scholarship_application", "language": "hi_roman", "target_scheme": None},
    {"text": "ವಿದ್ಯಾರ್ಥಿಗಳಿಗೆ ನೀಡುವ ವಿದ್ಯಾರ್ಥಿವೇತನಕ್ಕೆ ಅರ್ಜಿ ಹಾಕಿ.", "intent": "scholarship_application", "language": "kn", "target_scheme": None},
    {"text": "SSP portal nalli vidyarthi vetana apply madok help madi.", "intent": "scholarship_application", "language": "kn_roman", "target_scheme": "ssp"},
    {"text": "मुजे सरकारी चात्र विट्ति के लिए आवेदन करना है क्रिप्या आवेदन बहरने में मेरी मडद की जे", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": None},
    {"text": "ನಾನು ಸರ್ಕಾರಿ ವಿದ್ಯಾರ್ಥಿ ವೇತನಕ್ಕೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಕು ದಯವಿಟ್ಟು ಅರ್ಜಿ ತುಂಬಲು ಸಹಾಯ ಮಾಡಿ", "intent": "scholarship_application", "language": "noisy_asr", "target_scheme": None},
    {"text": "National scholarship portal registration guidelines for freshers.", "intent": "scholarship_application", "language": "en", "target_scheme": "nsp"},
    {"text": "Apply for minority student welfare scholarship award.", "intent": "scholarship_application", "language": "en", "target_scheme": None},

    # application_status
    {"text": "Could you tell me if my pending application has been approved?", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "Track my application progress online.", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "आवेदन पत्र की स्थिति क्या है, क्या कोई आपत्ति लगी है?", "intent": "application_status", "language": "hi", "target_scheme": None},
    {"text": "Mera status track karke batao application number se.", "intent": "application_status", "language": "hi_roman", "target_scheme": None},
    {"text": "ನನ್ನ ಅರ್ಜಿಯ ಸ್ಥಿತಿ ಎಲ್ಲಿದೆ ಎಂದು ಪರಿಶೀಲಿಸಿ.", "intent": "application_status", "language": "kn", "target_scheme": None},
    {"text": "SSP nalli application approve aagidya nodi status.", "intent": "application_status", "language": "kn_roman", "target_scheme": "ssp"},
    {"text": "check tracking status pending with department verification", "intent": "application_status", "language": "noisy_asr", "target_scheme": None},
    {"text": "application status portal lookup check", "intent": "application_status", "language": "noisy_asr", "target_scheme": None},
    {"text": "Is my government application sanctioned yet?", "intent": "application_status", "language": "en", "target_scheme": None},
    {"text": "When will the verification of my application finish?", "intent": "application_status", "language": "en", "target_scheme": None},

    # document_assistance
    {"text": "Please provide a checklist of certificates required to upload.", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "Help me scan and upload my caste and income proof.", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "प्रमाणपत्र अपलोड करने में समस्या आ रही है, मदद करें।", "intent": "document_assistance", "language": "hi", "target_scheme": None},
    {"text": "Kaunse certificates attach karne hai aavedan ke sath?", "intent": "document_assistance", "language": "hi_roman", "target_scheme": None},
    {"text": "ಯಾವ ದಾಖಲೆಗಳನ್ನು ನೀಡಬೇಕು ಎಂದು ಹೇಳಿ.", "intent": "document_assistance", "language": "kn", "target_scheme": None},
    {"text": "Income cert matthe caste proof upload mado vidhana.", "intent": "document_assistance", "language": "kn_roman", "target_scheme": None},
    {"text": "dastaavez scan upload certificate proof", "intent": "document_assistance", "language": "noisy_asr", "target_scheme": None},
    {"text": "dakhaale upload madalu aaguthilla error", "intent": "document_assistance", "language": "noisy_asr", "target_scheme": None},
    {"text": "File size limit for uploading income certificate PDF.", "intent": "document_assistance", "language": "en", "target_scheme": None},
    {"text": "Do I need gazetted officer attestation on uploaded documents?", "intent": "document_assistance", "language": "en", "target_scheme": None},

    # eshram_registration
    {"text": "Enroll me in the national e-shram registry for unorganized workers.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "I want to apply for eShram labour card benefits.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "मजदूरों के लिए ई-श्रम कार्ड का पंजीकरण कराएं।", "intent": "eshram_registration", "language": "hi", "target_scheme": "eshram"},
    {"text": "E-shram card ka application form open karo.", "intent": "eshram_registration", "language": "hi_roman", "target_scheme": "eshram"},
    {"text": "ಕಾರ್ಮಿಕರಿಗಾಗಿ ಇ-ಶ್ರಮ್ ನೋಂದಣಿ ಮಾಡಿಸಿ.", "intent": "eshram_registration", "language": "kn", "target_scheme": "eshram"},
    {"text": "Shramik e-shram portal nalli apply madodu hege?", "intent": "eshram_registration", "language": "kn_roman", "target_scheme": "eshram"},
    {"text": "eshram labour card apply register asangathit", "intent": "eshram_registration", "language": "noisy_asr", "target_scheme": "eshram"},
    {"text": "i shram card online form kaarmika", "intent": "eshram_registration", "language": "noisy_asr", "target_scheme": "eshram"},
    {"text": "Registration assistance for unorganized labour e-shram portal.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},
    {"text": "Create my new e-Shram worker account.", "intent": "eshram_registration", "language": "en", "target_scheme": "eshram"},

    # general_government_service
    {"text": "I need assistance accessing public administration services online.", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "How do I navigate government department portals for public benefits?", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "सरकारी सेवा केंद्र से जुड़ी योजनाओं में सहायता करें।", "intent": "general_government_service", "language": "hi", "target_scheme": None},
    {"text": "Government ki public welfare yojana me aavedan karna hai.", "intent": "general_government_service", "language": "hi_roman", "target_scheme": None},
    {"text": "ಸರ್ಕಾರದ ಸಾರ್ವಜನಿಕ ಸೇವೆಗಳನ್ನು ಆನ್‌ಲೈನ್‌ ಮೂಲಕ ಪಡೆಯುವುದು ಹೇಗೆ?", "intent": "general_government_service", "language": "kn", "target_scheme": None},
    {"text": "Citizen portal seva information bekithu.", "intent": "general_government_service", "language": "kn_roman", "target_scheme": None},
    {"text": "sarkari seve online registration portal", "intent": "general_government_service", "language": "noisy_asr", "target_scheme": None},
    {"text": "public citizen welfare scheme apply portal", "intent": "general_government_service", "language": "noisy_asr", "target_scheme": None},
    {"text": "Guide me through state citizen assistance portal services.", "intent": "general_government_service", "language": "en", "target_scheme": None},
    {"text": "Where can I apply for general government welfare programs?", "intent": "general_government_service", "language": "en", "target_scheme": None},

    # unknown
    {"text": "Can you recommend a recipe for making chicken biryani?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "What time does the supermarket close tonight?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "आज सोने का क्या भाव चल रहा है बाजार में?", "intent": "unknown", "language": "hi", "target_scheme": None},
    {"text": "Bhai ek mast gaana sunao na koi.", "intent": "unknown", "language": "hi_roman", "target_scheme": None},
    {"text": "ಈ ವಾರಾಂತ್ಯದಲ್ಲಿ ನೋಡಲು ಒಳ್ಳೆಯ ಚಲನಚಿತ್ರ ಯಾವುದು?", "intent": "unknown", "language": "kn", "target_scheme": None},
    {"text": "Train ticket book madoke IRCTC login aagthilla.", "intent": "unknown", "language": "kn_roman", "target_scheme": None},
    {"text": "weather today cricket score check news", "intent": "unknown", "language": "noisy_asr", "target_scheme": None},
    {"text": "What is the speed of light in vacuum?", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "Give me some money right now please urgent", "intent": "unknown", "language": "en", "target_scheme": None},
    {"text": "Ok thanks see you later bye", "intent": "unknown", "language": "en", "target_scheme": None},
]


def build_datasets():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(OUTPUT_DIR / "train.json", "w", encoding="utf-8") as f:
        json.dump(TRAIN_DATA, f, ensure_ascii=False, indent=2)

    with open(OUTPUT_DIR / "val.json", "w", encoding="utf-8") as f:
        json.dump(VAL_DATA, f, ensure_ascii=False, indent=2)

    with open(OUTPUT_DIR / "test.json", "w", encoding="utf-8") as f:
        json.dump(TEST_DATA, f, ensure_ascii=False, indent=2)

    print(f"Created datasets in {OUTPUT_DIR}:")
    print(f"  - train: {len(TRAIN_DATA)} samples (20 per intent)")
    print(f"  - val:   {len(VAL_DATA)} samples (8 per intent)")
    print(f"  - test:  {len(TEST_DATA)} samples (10 per intent)")
    print(f"  Total:   {len(TRAIN_DATA) + len(VAL_DATA) + len(TEST_DATA)} samples")


if __name__ == "__main__":
    build_datasets()
