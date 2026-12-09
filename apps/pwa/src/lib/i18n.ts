export type Lang = "ta" | "en";

// Tamil first. Every key has both languages (a unit test enforces non-empty values).
const dict = {
  appName: { ta: "குரல்", en: "Kural" },
  // navigation
  home: { ta: "முகப்பு", en: "Home" },
  receipts: { ta: "ரசீதுகள்", en: "Receipts" },
  practice: { ta: "பயிற்சி", en: "Practice" },
  settings: { ta: "அமைப்புகள்", en: "Settings" },
  profile: { ta: "என் விவரங்கள்", en: "My details" },
  guardian: { ta: "உதவியாளர்", en: "Helper" },
  privacy: { ta: "தரவு & தனியுரிமை", en: "Data & privacy" },
  mainNav: { ta: "முதன்மை", en: "Main" },
  switchLang: { ta: "Switch to English", en: "தமிழுக்கு மாற்று" },
  // talking
  holdToTalk: { ta: "பேச அழுத்திப் பிடிக்கவும்", en: "Hold to talk" },
  listening: { ta: "கேட்கிறேன்…", en: "Listening…" },
  typeInstead: { ta: "தட்டச்சு செய்யவும்", en: "Type instead" },
  send: { ta: "அனுப்பு", en: "Send" },
  micUnavailable: {
    ta: "மைக் கிடைக்கவில்லை. கீழே தட்டச்சு செய்யலாம்.",
    en: "The microphone isn't available. You can type below.",
  },
  heardNothing: { ta: "எனக்கு எதுவும் கேட்கவில்லை.", en: "I didn't hear anything." },
  voiceDown: {
    ta: "இப்போது குரலைக் கேட்க முடியவில்லை. தட்டச்சு செய்யலாம்.",
    en: "I can't hear right now. You can type instead.",
  },
  working: { ta: "வேலை நடக்கிறது…", en: "Working…" },
  connectionError: { ta: "இணைப்பில் பிழை", en: "Connection error" },
  // confirm / secret / result
  confirmTitle: { ta: "உறுதிப்படுத்தவும்", en: "Please confirm" },
  yes: { ta: "ஆம்", en: "Yes" },
  no: { ta: "இல்லை", en: "No" },
  sayOrType: { ta: "அல்லது சொல்லுங்கள் / தட்டச்சு செய்யுங்கள்", en: "Or say / type your answer" },
  secondsLeft: { ta: "விநாடிகள் மீதம்", en: "seconds left" },
  secretTitle: { ta: "ரகசிய எண்", en: "Secret number" },
  submit: { ta: "சமர்ப்பி", en: "Submit" },
  result: { ta: "முடிவு", en: "Result" },
  repeat: { ta: "மீண்டும் சொல்", en: "Repeat" },
  slower: { ta: "மெதுவாக", en: "Slower" },
  spellOut: { ta: "எண்களை ஒவ்வொன்றாக", en: "Spell out numbers" },
  stop: { ta: "நிறுத்து", en: "Stop" },
  stopped: { ta: "சரி, நிறுத்திவிட்டேன்.", en: "Okay, I have stopped." },
  newRequest: { ta: "புதிய கோரிக்கை", en: "New request" },
  blocked: { ta: "நிறுத்தப்பட்டது", en: "Stopped" },
  openFile: { ta: "கோப்பைத் திற", en: "Open the file" },
  captchaTitle: { ta: "இணையதளப் புதிர்", en: "Website puzzle" },
  captchaPicture: {
    ta: "இணையதளம் காட்டும் புதிர்ப் படம் (எழுத்துகளைப் படிக்க வேண்டும்)",
    en: "Puzzle picture from the website (letters to read)",
  },
  captchaAudio: { ta: "இணையதளத்தின் ஒலிப் புதிர்", en: "The website's audio puzzle" },
  captchaHelperIntro: {
    ta: "இணையதளம் ஒரு புதிர் கேட்கிறது. படத்தில் உள்ள எழுத்துகளை (அல்லது ஒலியில் கேட்பதை) தட்டச்சு செய்யுங்கள்:",
    en: "the website is asking for a puzzle. Type the letters in the picture (or what you hear):",
  },
  handoff: {
    ta: "இந்த இணையதளம் ஒரு மனிதரின் சரிபார்ப்பைக் கேட்கிறது. குரல் அதைச் செய்யாது; உதவி கேளுங்கள்.",
    en: "This website wants a human check. Kural won't do that; please ask someone to help.",
  },
  guardianWaiting: {
    ta: "உங்கள் உதவியாளரின் ஒப்புதலுக்காகக் காத்திருக்கிறேன்.",
    en: "Waiting for your helper to approve.",
  },
  guardianApproved: { ta: "உதவியாளர் ஒப்புதல் அளித்தார்.", en: "Your helper approved." },
  guardianDenied: { ta: "உதவியாளர் மறுத்தார்.", en: "Your helper said no." },
  guardianExpired: { ta: "உதவியாளரின் பதில் வரவில்லை.", en: "Your helper didn't answer in time." },
  // receipts
  whatDidYouDo: { ta: "நீ என்ன செய்தாய்?", en: "What did you do?" },
  noReceipts: { ta: "இன்னும் ரசீதுகள் இல்லை", en: "No receipts yet" },
  // practice
  practiceIntro: {
    ta: "இது பாதுகாப்பான பயிற்சி இணையதளம். உண்மையான கணக்குகள் எதுவும் பயன்படுத்தப்படாது.",
    en: "This is a safe practice website. No real accounts are used.",
  },
  tryBill: { ta: "என் பில் எவ்வளவு?", en: "How much is my bill?" },
  tryRequest: { ta: "மீட்டர் சோதனை கோரிக்கை", en: "Submit a meter check request" },
  // settings
  language: { ta: "மொழி", en: "Language" },
  comingSoon: {
    ta: "விரைவில் — தாய்மொழியாளர் சரிபார்ப்புக்குப் பிறகு",
    en: "Coming soon, after review by native speakers",
  },
  speechRate: { ta: "பேச்சு வேகம்", en: "Speech rate" },
  digitByDigit: { ta: "எண்களை ஒவ்வொன்றாகச் சொல்", en: "Speak numbers digit by digit" },
  dialect: { ta: "பேச்சு வழக்கு", en: "Dialect" },
  dialectNone: { ta: "குறிப்பிடவில்லை", en: "Not set" },
  dialectChennai: { ta: "சென்னை", en: "Chennai" },
  dialectKongu: { ta: "கொங்கு", en: "Kongu" },
  dialectMadurai: { ta: "மதுரை", en: "Madurai" },
  dialectNellai: { ta: "நெல்லை", en: "Tirunelveli" },
  sounds: { ta: "ஒலிக் குறிப்புகள் மற்றும் அதிர்வு", en: "Sounds and vibration" },
  serverVoice: { ta: "குரலின் சொந்தக் குரலில் பேசு", en: "Use Kural's own voice" },
  retention: {
    ta: "ரசீதுகள் 90 நாட்கள் வைக்கப்பட்டுப் பின்னர் தானாக நீக்கப்படும்.",
    en: "Receipts are kept for 90 days, then deleted automatically.",
  },
  // onboarding / auth
  welcome: { ta: "குரலுக்கு வரவேற்கிறோம்", en: "Welcome to Kural" },
  welcomeIntro: {
    ta: "நீங்கள் சொல்வதை இணையதளங்களில் குரல் செய்து, பதிலைப் படித்துச் சொல்லும்.",
    en: "Kural does what you ask on websites and reads the answer to you.",
  },
  chooseLanguage: { ta: "மொழியைத் தேர்ந்தெடுக்கவும்", en: "Choose your language" },
  yourName: { ta: "உங்களை எப்படி அழைக்கட்டும்?", en: "What should I call you?" },
  createPasskey: { ta: "புதிய கணக்கு (கைரேகை / PIN)", en: "New account (fingerprint / PIN)" },
  passkeyHelp: {
    ta: "உங்கள் கைபேசியின் கைரேகை, முகம் அல்லது PIN மூலம் பாதுகாக்கப்படும். கடவுச்சொல் தேவையில்லை.",
    en: "Protected by your phone's fingerprint, face or PIN. No password needed.",
  },
  haveAccount: { ta: "ஏற்கனவே கணக்கு உள்ளது", en: "I already have an account" },
  useCode: { ta: "கைபேசி எண்ணுக்கு குறியீடு", en: "Send a code to my phone" },
  phone: { ta: "கைபேசி எண்", en: "Phone number" },
  code: { ta: "6 இலக்கக் குறியீடு", en: "6-digit code" },
  sendCode: { ta: "குறியீடு அனுப்பு", en: "Send code" },
  verify: { ta: "சரிபார்", en: "Verify" },
  codeSent: {
    ta: "இந்த எண் பதிவு செய்யப்பட்டிருந்தால், குறியீடு அனுப்பப்பட்டது.",
    en: "If this number is registered, a code has been sent.",
  },
  signInFailed: {
    ta: "உள்நுழைய முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
    en: "Couldn't sign in. Please try again.",
  },
  noPasskeySupport: {
    ta: "இந்த உலாவி கைரேகை/PIN உள்நுழைவை ஆதரிக்கவில்லை. குறியீட்டைப் பயன்படுத்தவும்.",
    en: "This browser can't use fingerprint/PIN sign-in. Please use a phone code.",
  },
  devSignIn: { ta: "டெவலப்பர் உள்நுழைவு", en: "Developer sign-in" },
  signOut: { ta: "வெளியேறு", en: "Sign out" },
  loading: { ta: "ஏற்றுகிறது…", en: "Loading…" },
  // consent
  consentTitle: { ta: "உங்கள் அனுமதி", en: "Your permission" },
  agree: { ta: "ஒப்புக்கொள்கிறேன்", en: "I agree" },
  notNow: { ta: "இப்போது வேண்டாம்", en: "Not now" },
  readAloud: { ta: "படித்துக் காட்டு", en: "Read it to me" },
  sayYesToAgree: {
    ta: "ஒப்புக்கொள்ள 'ஆம்' என்று சொல்லுங்கள் அல்லது பொத்தானை அழுத்துங்கள்.",
    en: "Say 'yes' or press the button to agree.",
  },
  // re-auth
  reauthTitle: { ta: "இது நீங்கள்தானா?", en: "Is this you?" },
  reauthIntro: {
    ta: "இந்த மாற்றத்துக்கு முன் உங்கள் கைரேகை / PIN அல்லது குறியீட்டால் உறுதிப்படுத்தவும்.",
    en: "Before this change, please confirm with your fingerprint / PIN or a code.",
  },
  usePasskey: { ta: "கைரேகை / PIN பயன்படுத்து", en: "Use fingerprint / PIN" },
  cancel: { ta: "ரத்து செய்", en: "Cancel" },
  // profile
  profileIntro: {
    ta: "சேமித்த விவரங்களின் கடைசி 4 இலக்கங்கள் மட்டுமே காட்டப்படும்.",
    en: "Only the last 4 digits of saved details are ever shown.",
  },
  field: { ta: "விவரம்", en: "Detail" },
  fieldServiceNumber: { ta: "மின் சேவை எண்", en: "Electricity service number" },
  fieldPhone: { ta: "கைபேசி எண்", en: "Phone number" },
  value: { ta: "மதிப்பு", en: "Value" },
  save: { ta: "சேமி", en: "Save" },
  saved: { ta: "சேமிக்கப்பட்டது.", en: "Saved." },
  remove: { ta: "நீக்கு", en: "Remove" },
  removed: { ta: "நீக்கப்பட்டது.", en: "Removed." },
  endingIn: { ta: "இல் முடிகிறது", en: "ending in" },
  noProfile: { ta: "சேமித்த விவரங்கள் எதுவும் இல்லை.", en: "No saved details." },
  // guardian
  guardianIntro: {
    ta: "நம்பிக்கையான ஒருவரை உதவியாளராகச் சேர்க்கலாம். பணம் செலுத்துதல் போன்ற மாற்ற முடியாத செயல்களுக்கு அவரின் ஒப்புதலும் தேவைப்படும்.",
    en: "You can add someone you trust as a helper. Actions that can't be undone, like payments, will also need their approval.",
  },
  helperPhone: { ta: "உதவியாளரின் கைபேசி எண்", en: "Helper's phone number" },
  addHelper: { ta: "உதவியாளரைச் சேர்", en: "Add helper" },
  pairingCode: {
    ta: "இந்தக் குறியீட்டை உங்கள் உதவியாளரிடம் சொல்லுங்கள்:",
    en: "Read this code to your helper:",
  },
  // guardian (user side)
  helperStatusPending: {
    ta: "உங்கள் உதவியாளர் குறியீட்டை உள்ளிடக் காத்திருக்கிறேன்.",
    en: "Waiting for your helper to enter the code.",
  },
  helperActive: { ta: "உதவியாளர் சேர்க்கப்பட்டுள்ளார்", en: "Your helper" },
  helperEnding: { ta: "எண் முடிவு", en: "number ending" },
  removeHelper: { ta: "உதவியாளரை நீக்கு", en: "Remove helper" },
  removeHelperAsk: {
    ta: "உதவியாளரை நீக்கட்டுமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
    en: "Remove your helper? Say yes or no.",
  },
  helperActivity: { ta: "உதவியாளர் செய்தவை", en: "What your helper did" },
  activityApproved: { ta: "ஒப்புதல் அளித்தார்", en: "approved" },
  activityDenied: { ta: "மறுத்தார்", en: "said no" },
  activityUsed: { ta: "ரகசிய எண்ணைத் தட்டச்சு செய்தார்", en: "typed a secret" },
  activityPending: { ta: "பதிலுக்குக் காத்திருக்கிறது", en: "waiting" },
  activityOther: { ta: "பதில் இல்லை", en: "no answer" },
  askHelper: { ta: "என் உதவியாளரைத் தட்டச்சு செய்யச் சொல்", en: "Ask my helper to type it" },
  helperPageLink: {
    ta: "உங்கள் உதவியாளர் இந்தப் பக்கத்தைத் திறக்க வேண்டும்:",
    en: "Your helper should open this page:",
  },
  // helper pages (the helper's own phone; no account)
  helperTitle: { ta: "குரல் உதவியாளர்", en: "Kural helper" },
  helperPairIntro: {
    ta: "உங்களுக்குத் தெரிந்தவர் தன் குரல் உதவியாளராக உங்களைச் சேர்க்க விரும்புகிறார். அவர் சொன்ன 6 இலக்கக் குறியீட்டையும் உங்கள் கைபேசி எண்ணையும் உள்ளிடுங்கள்.",
    en: "Someone you know wants you as their Kural helper. Enter your phone number and the 6-digit code they read to you.",
  },
  pairingCodeLabel: { ta: "அவர் சொன்ன குறியீடு", en: "Code they read to you" },
  otpLabel: { ta: "WhatsApp-இல் வந்த குறியீடு", en: "Code sent to your WhatsApp" },
  notifyMe: {
    ta: "இந்தக் கைபேசியில் அறிவிப்புகளைப் பெறு",
    en: "Get approval requests on this phone",
  },
  helperVerified: {
    ta: "சரிபார்க்கப்பட்டது. இப்போது அவர் 'ஆம்' என்று சொன்னதும் நீங்கள் உதவியாளர் ஆவீர்கள்.",
    en: "Verified. You become their helper once they say yes.",
  },
  helperFailed: {
    ta: "இது முடியவில்லை. குறியீட்டையும் எண்ணையும் சரிபார்க்கவும்.",
    en: "That didn't work. Check the code and the number.",
  },
  approveIntro: { ta: "இதை அனுமதிக்கக் கேட்கிறார்:", en: "asks you to approve:" },
  approve: { ta: "அனுமதி", en: "Approve" },
  deny: { ta: "மறு", en: "Deny" },
  approvedDone: { ta: "அனுமதித்தீர்கள். நன்றி.", en: "You approved. Thank you." },
  deniedDone: { ta: "மறுத்தீர்கள். எதுவும் செய்யப்படாது.", en: "You said no. Nothing will be done." },
  linkInvalid: {
    ta: "இந்த இணைப்பு காலாவதியானது அல்லது ஏற்கனவே பயன்படுத்தப்பட்டது.",
    en: "This link has expired or was already used.",
  },
  secretIntro: { ta: "இதைத் தட்டச்சு செய்யக் கேட்கிறார்:", en: "asks you to type in:" },
  secretSent: { ta: "அனுப்பப்பட்டது. நன்றி.", en: "Sent. Thank you." },
  // privacy
  privacyIntro: {
    ta: "உங்கள் தகவல்கள் உங்களுடையவை. இங்கே அனுமதியைத் திரும்பப் பெறலாம், சாதனங்களை நீக்கலாம், எல்லாவற்றையும் அழிக்கலாம்.",
    en: "Your data is yours. Here you can withdraw permission, remove devices and delete everything.",
  },
  consentGiven: { ta: "அனுமதி அளிக்கப்பட்டுள்ளது", en: "Permission given" },
  consentNotGiven: { ta: "அனுமதி இல்லை", en: "No permission" },
  withdraw: { ta: "அனுமதியைத் திரும்பப் பெறு", en: "Withdraw permission" },
  backupPhone: { ta: "காப்பு உள்நுழைவு எண்", en: "Backup sign-in phone" },
  devices: { ta: "உங்கள் சாதனங்கள்", en: "Your devices" },
  thisDevice: { ta: "இந்தச் சாதனம்", en: "This device" },
  removeDevice: { ta: "சாதனத்தை நீக்கு", en: "Remove device" },
  deleteData: { ta: "என் தரவை நீக்கு", en: "Delete my data" },
  deleteWarning: {
    ta: "இது உங்கள் கணக்கு, சேமித்த விவரங்கள், ரசீதுகள் அனைத்தையும் நிரந்தரமாக நீக்கும்.",
    en: "This permanently deletes your account, saved details and receipts.",
  },
  deleteConfirm: { ta: "ஆம், எல்லாவற்றையும் நீக்கு", en: "Yes, delete everything" },
  // channels (v2): WhatsApp and phone links
  channels: { ta: "இணைப்புகள்", en: "Channels" },
  channelsIntro: {
    ta: "உங்கள் வாட்ஸ்அப் எண்ணை இணைத்தால், குரல் செய்தி அனுப்பியும் குரலைப் பயன்படுத்தலாம். பணம் அல்லது சமர்ப்பிப்பை உறுதிப்படுத்த இந்தச் செயலி அல்லது உங்கள் உதவியாளர் தேவை.",
    en: "Link your WhatsApp number to use Kural by voice note too. Submitting anything still needs this app or your helper to confirm.",
  },
  noChannels: { ta: "இன்னும் எதுவும் இணைக்கப்படவில்லை.", en: "Nothing linked yet." },
  linkedWhatsapp: { ta: "வாட்ஸ்அப், கடைசி எண்கள்", en: "WhatsApp, ending" },
  linkedPhone: { ta: "தொலைபேசி, கடைசி எண்கள்", en: "Phone, ending" },
  unlink: { ta: "இணைப்பை நீக்கு", en: "Unlink" },
  linkWhatsapp: { ta: "வாட்ஸ்அப்பை இணை", en: "Link WhatsApp" },
  linkPhone: { ta: "தொலைபேசி அழைப்பை இணை", en: "Link phone calls" },
  documents: { ta: "ஆவணங்கள்", en: "Documents" },
  documentsIntro: {
    ta: "பில், தேர்வு முடிவு அல்லது கடிதத்தைப் புகைப்படம் எடுங்கள் அல்லது PDF-ஐத் தேர்ந்தெடுங்கள். தொகைகள், தேதிகள், எண்களைப் படித்துச் சொல்வேன். ஆவணத்தில் உள்ள எதையும் நான் செய்ய மாட்டேன்.",
    en: "Photograph a bill, result or letter, or choose a PDF. I'll read out the amounts, dates and numbers. I never act on anything written in a document.",
  },
  takePhoto: { ta: "புகைப்படம் எடு", en: "Take a photo" },
  chooseFile: { ta: "கோப்பைத் தேர்ந்தெடு", en: "Choose a file" },
  sendAnyway: { ta: "இருந்தாலும் அனுப்பு", en: "Send it anyway" },
  documentReading: { ta: "படிக்கிறேன்…", en: "Reading…" },
  documentFailed: {
    ta: "இதைப் படிக்க முடியவில்லை. PDF அல்லது தெளிவான புகைப்படம், 5 MB-க்குள், 10 பக்கங்களுக்குள்.",
    en: "I couldn't read that. Use a PDF or a clear photo, under 5 MB and 10 pages.",
  },
  documentDeleted: { ta: "ஆவணம் நீக்கப்பட்டது.", en: "Document deleted." },
  whatIFound: { ta: "நான் கண்டவை", en: "What I found" },
  notSure: { ta: "உறுதியில்லை", en: "not sure" },
  recentDocuments: { ta: "சமீபத்திய ஆவணங்கள் (7 நாள்)", en: "Recent documents (7 days)" },
  noDocuments: { ta: "ஆவணங்கள் இல்லை.", en: "No documents." },
  hearAgain: { ta: "மீண்டும் கேள்", en: "Hear again" },
  delete: { ta: "நீக்கு", en: "Delete" },
  doc_bill: { ta: "பில்", en: "Bill" },
  doc_result: { ta: "தேர்வு முடிவு", en: "Result" },
  doc_notice: { ta: "அறிவிப்பு", en: "Notice" },
  doc_letter: { ta: "கடிதம்", en: "Letter" },
  doc_other: { ta: "ஆவணம்", en: "Document" },
  photoDark: {
    ta: "படம் இருட்டாக உள்ளது. வெளிச்சத்துக்கு நகருங்கள்.",
    en: "It's too dark. Move to more light.",
  },
  photoBlurry: {
    ta: "படம் மங்கலாக உள்ளது. கைபேசியை அசையாமல் பிடியுங்கள்.",
    en: "It's blurry. Hold the phone still.",
  },
  photoCutLeft: {
    ta: "இடது பக்கம் வெட்டுப்பட்டுள்ளது. கைபேசியை இடப்பக்கம் நகர்த்துங்கள்.",
    en: "The left side is cut off. Move the phone left.",
  },
  photoCutRight: {
    ta: "வலது பக்கம் வெட்டுப்பட்டுள்ளது. கைபேசியை வலப்பக்கம் நகர்த்துங்கள்.",
    en: "The right side is cut off. Move the phone right.",
  },
  photoCutTop: {
    ta: "மேல் பகுதி வெட்டுப்பட்டுள்ளது. கைபேசியை மேலே நகர்த்துங்கள்.",
    en: "The top is cut off. Move the phone up.",
  },
  photoCutBottom: {
    ta: "கீழ்ப் பகுதி வெட்டுப்பட்டுள்ளது. கைபேசியை கீழே நகர்த்துங்கள்.",
    en: "The bottom is cut off. Move the phone down.",
  },
  linkCodePhoneHow: {
    ta: "10 நிமிடத்துக்குள், இணைக்க வேண்டிய எண்ணிலிருந்து குரலை அழைத்து, இந்த 6 எண்களை அழுத்துங்கள். இதை யாரிடமும் சொல்ல வேண்டாம்.",
    en: "Within 10 minutes, call Kural from the number you want to link and key in these 6 digits. Don't share it with anyone.",
  },
  phonePin: { ta: "தொலைபேசி PIN", en: "Phone PIN" },
  phonePinIntro: {
    ta: "அழைப்பில் உங்கள் தகவலைப் பயன்படுத்தும் முன் குரல் இந்த PIN-ஐக் கேட்கும். 4 முதல் 6 எண்கள்; 1234 போன்ற எளிதானவை ஏற்கப்படாது.",
    en: "Kural asks for this PIN on a call before it uses your details. 4 to 6 digits; easy ones like 1234 are refused.",
  },
  phonePinSet: { ta: "PIN அமைக்கப்பட்டுள்ளது.", en: "A PIN is set." },
  phonePinNotSet: { ta: "PIN இன்னும் அமைக்கப்படவில்லை.", en: "No PIN yet." },
  phonePinLocked: {
    ta: "பல தவறான முயற்சிகளால் PIN பூட்டப்பட்டுள்ளது. புதிய PIN அமைத்தால் திறக்கும்.",
    en: "The PIN is locked after too many wrong tries. Setting a new PIN unlocks it.",
  },
  newPhonePin: { ta: "புதிய PIN", en: "New PIN" },
  savePhonePin: { ta: "PIN-ஐ சேமி", en: "Save PIN" },
  phonePinSaved: { ta: "PIN சேமிக்கப்பட்டது.", en: "PIN saved." },
  phonePinRejected: {
    ta: "இந்த PIN ஏற்கப்படவில்லை. எளிதில் ஊகிக்க முடியாத 4 முதல் 6 எண்களைத் தேர்ந்தெடுங்கள்.",
    en: "That PIN wasn't accepted. Choose 4 to 6 digits that are hard to guess.",
  },
  linkCodeIs: { ta: "உங்கள் இணைப்புக் குறியீடு", en: "Your link code" },
  linkCodeHow: {
    ta: "10 நிமிடத்துக்குள், இணைக்க வேண்டிய வாட்ஸ்அப் எண்ணிலிருந்து இந்த 6 எண்களை குரலுக்கு அனுப்புங்கள். இதை யாரிடமும் சொல்ல வேண்டாம்.",
    en: "Within 10 minutes, send these 6 digits to Kural from the WhatsApp number you want to link. Don't share it with anyone.",
  },
  continueOpening: { ta: "திறக்கிறேன்…", en: "Opening…" },
  continueExpired: {
    ta: "இந்த இணைப்பு காலாவதியாகிவிட்டது அல்லது உங்களுடையது அல்ல. வாட்ஸ்அப்பில் மீண்டும் கேளுங்கள்.",
    en: "This link has expired or isn't yours. Please ask again on WhatsApp.",
  },
  // offline
  offlineTitle: { ta: "இணைய இணைப்பு இல்லை", en: "No internet connection" },
  offlineBody: {
    ta: "குரல் இணையதளங்களில் வேலை செய்வதால் இணையம் தேவை. இணைப்பு வந்ததும் இந்தத் திரை தானாக மாறும்.",
    en: "Kural works on websites, so it needs the internet. This screen will change by itself when you are back online.",
  },
} as const;

export type Key = keyof typeof dict;
export const KEYS = Object.keys(dict) as Key[];

export function t(key: Key, lang: Lang): string {
  return dict[key][lang];
}
