# Sign-up form for your Telegram group

`create_signup_form.gs` makes a Google Form where people **ask to join** your group, and a Google Sheet that
collects their answers. You then download the sheet and import it into TG Member Manager. Everyone on it
ticked "Yes, add me", so the list is made of people who agreed.

The form asks for:

| Question | Required | Notes |
|---|---|---|
| Your name | yes | |
| Phone number | yes | `012 345 678`, `+855 12 345 678`, Khmer digits are fine |
| Telegram username (optional) | no | helps when someone hides their number on Telegram |
| Do you agree to be added to our group? | yes | one tick box: "Yes, add me to …" |

## Make the form (once, about 2 minutes)

1. Open <https://script.google.com> while signed in to your Google account and press **New project**.
2. Delete the sample code, then paste everything from `create_signup_form.gs`.
3. At the top, change `GROUP_NAME` to your group's name and `FROM` to your shop or app name.
4. Press **Save**, then **Run** (the function `createSignupForm` is selected).
5. Google asks for permission the first time: **Review permissions** → choose your account → **Allow**.
   If you see "Google hasn't verified this app", click **Advanced → Go to … (unsafe)**. This only means you
   wrote the script yourself.
6. When it finishes, the **Execution log** shows three links:
   - **Share this link**: post it on your Facebook page, TikTok bio, ads, channel or in your chats.
   - **Edit the form**: change texts or colours, or add a header image, in Google Forms.
   - **Answers (sheet)**: where sign-ups arrive.

The form and the sheet are saved in your Google Drive. Run the script only once. Each run makes another form.

## Import the sign-ups into the app

1. Open the **Answers** sheet → **File → Download → Comma-separated values (.csv)** or **Microsoft Excel (.xlsx)**.
2. In TG Member Manager, **Members → Import list** and pick the downloaded file (keep **Local numbers** on
   +855 Cambodia, so `012 345 678` becomes `+855 12 345 678`).
3. Press **Check list**, tick *"Everyone on this list agreed…"*, choose your group and press **Start adding**.

Next time, download the sheet again: people already in the group show as **Already member** and don't count
toward the daily limit.

## Changing the questions

You can change the description, help texts and the confirmation message in Google Forms. Keep the words
**name**, **Phone number** and **Telegram username** in those three question titles, and don't add other
questions with "phone", "number", "telegram" or "user" in the title: the app finds its columns by those words.
