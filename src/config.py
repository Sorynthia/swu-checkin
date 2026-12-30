from urllib.parse import urlencode

APP_ORIGIN = "https://ehallxgdt.swu.edu.cn"
APP_NAME = "swmcqdkappswu"
APP_ID = "7888298217184847"
APP_ENTRY = APP_ORIGIN + "/xsfwdt/sys/" + APP_NAME + "/*default/index.do"
CAS_ENTRY = "https://uaaap.swu.edu.cn/cas/login?" + urlencode({
    "service": APP_ENTRY + "#/jrqd", "federalEnable": "true",
})
IDM_LOGIN = "https://idm.swu.edu.cn/am/UI/Login"
CAPTCHA = "https://idm.swu.edu.cn/am/validate.code"
VERIFY_CAPTCHA = "https://idm.swu.edu.cn/am/validatecode/verify.do"
PUBLIC_API = APP_ORIGIN + "/xsfwdt/sys/swpubapp/NewMobileAPIController/"
CHECKIN_API = APP_ORIGIN + "/xsfwdt/sys/" + APP_NAME + "/MobileJrqdController/"
QUERY_CHECKIN = CHECKIN_API + "getKqInfo.do"
ADD_CHECKIN = CHECKIN_API + "addKqInfo.do"
ALLOWED_HOSTS = frozenset({"idm.swu.edu.cn", "uaaap.swu.edu.cn", "ehallxgdt.swu.edu.cn"})
