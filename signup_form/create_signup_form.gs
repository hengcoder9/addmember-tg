/**
 * Creates a Google Form where people sign up to join your Telegram group, plus a Google Sheet that
 * collects the answers. The sheet downloads straight into TG Member Manager (Members → Import list).
 *
 * How to use (see README.md in this folder):
 *   1. Open https://script.google.com → New project, paste this whole file, and change GROUP_NAME below.
 *   2. Press Run (function createSignupForm) and allow access when Google asks.
 *   3. Open View → Logs (or the Execution log): it shows the link to share, the edit link and the sheet.
 *
 * Keep the question titles as they are: TG Member Manager finds the columns by these words
 * ("name", "phone number", "Telegram username"). Other text (description, help text) can be changed freely.
 */

// ---- change these ------------------------------------------------------------------------------
const GROUP_NAME = 'My Telegram group';   // your group's name, as people know it
const FROM = 'us';                        // who runs it, e.g. your shop or app name
// -------------------------------------------------------------------------------------------------

function createSignupForm() {
  const form = FormApp.create('Join ' + GROUP_NAME + ' on Telegram');
  form.setDescription(
      'Want to join ' + GROUP_NAME + ' on Telegram? Leave your name and the phone number of your ' +
      'Telegram account and ' + FROM + ' will add you.\n\n' +
      'Your number is used only to add you to the group. You can leave the group at any time.');
  form.setCollectEmail(false);
  form.setAllowResponseEdits(false);
  form.setConfirmationMessage(
      'Thank you! You will be added to ' + GROUP_NAME + ' soon. ' +
      'If your Telegram privacy settings block being added, you will get an invite link in a message instead.');

  form.addTextItem()
      .setTitle('Your name')
      .setRequired(true);

  form.addTextItem()
      .setTitle('Phone number')
      .setHelpText('The number of your Telegram account, e.g. 012 345 678 or +855 12 345 678')
      .setRequired(true)
      .setValidation(FormApp.createTextValidation()
          .setHelpText('Enter a phone number, e.g. 012 345 678')
          .requireTextMatchesPattern('^[+]?[0-9០-៩ ().-]{8,20}$')
          .build());

  form.addTextItem()
      .setTitle('Telegram username (optional)')
      .setHelpText('If you have one, e.g. @yourname. It helps if your number is hidden on Telegram.')
      .setValidation(FormApp.createTextValidation()
          .setHelpText('A Telegram username has letters, numbers and _ only, e.g. @yourname')
          .requireTextMatchesPattern('^@?[A-Za-z][A-Za-z0-9_]{3,31}$')
          .build());

  form.addCheckboxItem()
      .setTitle('Do you agree to be added to our group?')
      .setChoiceValues(['Yes, add me to ' + GROUP_NAME])
      .setRequired(true);

  // answers go to a new Google Sheet
  const ss = SpreadsheetApp.create(GROUP_NAME + ' sign-ups');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());
  SpreadsheetApp.flush();
  const book = SpreadsheetApp.openById(ss.getId());
  const responses = book.getSheets().filter(function (s) { return s.getFormUrl(); })[0];
  if (responses) {
    // only the answers sheet, first: the app imports the first sheet of an Excel file
    book.getSheets().forEach(function (s) {
      if (s.getSheetId() !== responses.getSheetId()) book.deleteSheet(s);
    });
    responses.getRange('C:C').setNumberFormat('@');   // keep phone numbers as typed (leading 0, +)
  }

  if (typeof form.setPublished === 'function') form.setPublished(true);   // newer Google Forms
  form.setAcceptingResponses(true);

  const link = form.getPublishedUrl();
  let short = link;
  try { short = form.shortenFormUrl(link); } catch (e) { /* the long link works too */ }
  Logger.log('Share this link:  ' + short);
  Logger.log('Edit the form:    ' + form.getEditUrl());
  Logger.log('Answers (sheet):  ' + ss.getUrl());
}
