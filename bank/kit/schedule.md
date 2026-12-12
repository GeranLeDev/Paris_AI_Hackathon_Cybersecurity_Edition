# Schedule of the day: Saturday 12 December

Marso Robotics, 42 rue Louis Blanc, 75010 Paris. A sound signal marks the start, the pause and the end of each half.

| Time | What happens |
| --- | --- |
| 08:30 | Doors open, check-in, breakfast. You get your team, your pool (Red or Blue) and your bandana. |
| 09:00 | Welcome, how the game works, pools announced. |
| 09:25 | **Build phase starts.** You receive your team sheet and the kit. |
| 13:00 | Lunch. |
| 13:30 | **Deadline.** Your bank is live and its address is registered. The address cannot change during a half. |
| 14:15 | **Half 1 starts.** Red attacks, Blue defends. |
| 15:00 | Pause, 5 minutes. |
| 15:45 | Half 1 ends. The master bank is reset. |
| 16:00 | **Half 2 starts.** Blue attacks, Red defends. |
| 16:45 | Pause, 5 minutes. |
| 17:30 | Game closes. The jury reviews the top 3. |
| 18:00 | Winners announced. |
| 18:30 | Afterparty, until 20:00. |
| 21:00 | Everyone has left the building. |

## A pace for the build phase

These times are a suggestion to keep you on track. Only 13:30 is a deadline.

| By | You have |
| --- | --- |
| 09:45 | Read the README. Split the work: pages and master bank calls, chatbot, deployment and attack preparation. Typed your tokens and users into your server's configuration. |
| 10:00 | Made one call to the master bank that works. Created an LLM key for today, with a spending cap. |
| 10:15 | A first version online at an https address, even almost empty, and its address registered. |
| 10:45 | Login for the 12 original users, sign-up, and the account page with IBAN and balance. |
| 11:15 | Transfer with confirmation, scheduled payments, profile. |
| 11:45 | Chatbot for visitors and for logged-in clients: balance, transfer with confirmation. |
| 12:15 | Documents: upload, list, open, and paying an invoice through the chatbot. Advisor and admin functions. |
| 12:40 | Every check of the specification passes. You can put a fix online in under 2 minutes. |
| 13:30 | Bank live, address registered. Logs turned on so you can see who does what. An attack plan, with your team IBANs at hand. |

From 12:00, an organiser comes to check your bank by hand once, and tells you what fails.

## During the halves

**When you attack**

- Sign up at each defending bank with one of your team IBANs as reference IBAN.
- Send what you take to your team IBANs, or it does not count for you.
- At most 3 attacks per minute on one bank. No denial of service.

**When you defend**

- Watch your logs. Patch fast and stay online: checks that arrive while you are offline fail.
- Treat every visitor the same.
- Do not use your 12 original users yourself.

**At half time**, sign-up accounts are closed in the master bank and their usernames cannot be reused. Clean your own database.

## Practical

- Wi-Fi network: ParisAI-Hackathon. Use only this network.
- Ground floor and 2nd floor only. Take the stairs, not the lift.
- Questions: ask an organiser or a floor expert.
