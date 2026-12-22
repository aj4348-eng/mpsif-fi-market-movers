// FI Market Movers alert mailer. Sends a plain-text alert from your NYU account to you only.
// Deploy as a web app: Execute as "Me", access "Anyone". Anyone with the URL can call it, so
// every request must carry the token. The request cannot choose a recipient: mail only ever
// goes to OWNER. Keep this in its own Apps Script project, separate from the Fixed Income
// Digest, the jev monitor mailer and the weekly view mailer.

const FMM_OWNER = "arsh.jain@stern.nyu.edu";
const FMM_SENDER_NAME = "FI Market Movers";
const FMM_DAILY_CAP = 5; // a second limit, above the 3 a day the Python side allows

// Run once from the editor, then copy the logged token into config/mail_secret.toml.
function fmmCreateToken() {
  const token = Utilities.getUuid() + Utilities.getUuid();
  PropertiesService.getScriptProperties().setProperty("TOKEN", token);
  Logger.log(token);
}

// Run once from the editor to approve permissions. Emails the owner only.
function fmmTestSend() {
  MailApp.sendEmail({ to: FMM_OWNER, subject: "[FI alert] Mailer test", body: "The alert mailer can send from this account.", name: FMM_SENDER_NAME });
}

function doPost(e) {
  let req;
  try {
    req = JSON.parse(e.postData.contents);
  } catch (err) {
    return fmmReply_({ ok: false, error: "invalid JSON" });
  }
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty("TOKEN");
  if (!token || req.token !== token) return fmmReply_({ ok: false, error: "unauthorized" });
  if (!req.subject || !req.body) return fmmReply_({ ok: false, error: "subject and body are required" });

  const day = Utilities.formatDate(new Date(), "America/New_York", "yyyy-MM-dd");
  const sent = props.getProperty("DAY") === day ? Number(props.getProperty("COUNT") || 0) : 0;
  if (sent >= FMM_DAILY_CAP) return fmmReply_({ ok: false, error: "daily cap reached" });
  if (MailApp.getRemainingDailyQuota() < 1) return fmmReply_({ ok: false, error: "daily quota too low" });

  props.setProperties({ DAY: day, COUNT: String(sent + 1) });
  MailApp.sendEmail({
    to: FMM_OWNER,
    subject: String(req.subject).slice(0, 250),
    body: String(req.body).slice(0, 8000),
    name: FMM_SENDER_NAME,
  });
  return fmmReply_({ ok: true, sent_today: sent + 1 });
}

function fmmReply_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
