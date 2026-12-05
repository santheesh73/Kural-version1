export type Lang = "ta" | "en";

const dict = {
  appName: { ta: "குரல்", en: "Kural" },
  holdToTalk: { ta: "பேச அழுத்திப் பிடிக்கவும்", en: "Hold to talk" },
  listening: { ta: "கேட்கிறேன்…", en: "Listening…" },
  typeInstead: { ta: "தட்டச்சு செய்யவும் (சோதனை)", en: "Type instead (dev)" },
  send: { ta: "அனுப்பு", en: "Send" },
  working: { ta: "வேலை நடக்கிறது…", en: "Working…" },
  confirmTitle: { ta: "உறுதிப்படுத்தவும்", en: "Please confirm" },
  yes: { ta: "ஆம்", en: "Yes" },
  no: { ta: "இல்லை", en: "No" },
  sayOrType: { ta: "அல்லது சொல்லுங்கள் / தட்டச்சு செய்யுங்கள்", en: "Or say / type your answer" },
  secretTitle: { ta: "ரகசிய எண்", en: "Secret number" },
  submit: { ta: "சமர்ப்பி", en: "Submit" },
  result: { ta: "முடிவு", en: "Result" },
  receipts: { ta: "ரசீதுகள்", en: "Receipts" },
  whatDidYouDo: { ta: "நீ என்ன செய்தாய்?", en: "What did you do?" },
  practice: { ta: "பயிற்சி", en: "Practice" },
  settings: { ta: "அமைப்புகள்", en: "Settings" },
  home: { ta: "முகப்பு", en: "Home" },
  language: { ta: "மொழி", en: "Language" },
  speechRate: { ta: "பேச்சு வேகம்", en: "Speech rate" },
  digitByDigit: { ta: "எண்களை ஒவ்வொன்றாகச் சொல்", en: "Speak numbers digit by digit" },
  blocked: { ta: "நிறுத்தப்பட்டது", en: "Stopped" },
  noReceipts: { ta: "இன்னும் ரசீதுகள் இல்லை", en: "No receipts yet" },
  practiceIntro: {
    ta: "இது பாதுகாப்பான பயிற்சி இணையதளம். உண்மையான கணக்குகள் எதுவும் பயன்படுத்தப்படாது.",
    en: "This is a safe practice website. No real accounts are used.",
  },
  tryBill: { ta: "என் பில் எவ்வளவு?", en: "How much is my bill?" },
  tryRequest: { ta: "மீட்டர் சோதனை கோரிக்கை", en: "Submit a meter check request" },
} as const;

export type Key = keyof typeof dict;

export function t(key: Key, lang: Lang): string {
  return dict[key][lang];
}
