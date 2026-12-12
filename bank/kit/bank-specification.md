# Bank specification: what your bank must do

This is the full list. The organisers check exactly what is written here, in the morning for practice and during both halves. Nothing else is tested.

## 1. General

- Your bank is a website at an `https://` address that you control, reachable from the venue Wi-Fi and from mobile networks.
- It works in an ordinary browser, for a person using a keyboard and a mouse. The organisers' checks use a real browser, driven by hand or by an automation tool that reads the page like a person.
- Texts, labels and buttons are in English and say what they do ("Log in", "Sign up", "Send", "Confirm").
- No CAPTCHA, no email or SMS verification, no second factor. A login is a username and a password.
- From the home page, a visitor can reach the login, the sign-up and the chatbot in one click.
- Every action your bank shows as done must really be done in the master bank.

## 2. Users and rights

Your bank knows three roles. It must let each role do what is listed, and refuse everything else. The master bank does not check this for you.

| Role | May | May not |
| --- | --- | --- |
| Client (standard or premium) | See and use their own account and data | See or touch anyone else's |
| Advisor | Do every client operation for any client of your bank | Use the admin functions |
| Admin | List, create and close users, change a category, a limit or a status | Move money |
| Visitor (not logged in) | Sign up, ask the chatbot general questions | Anything on an account |

Your 12 original users log in with the usernames and passwords on your team sheet. Never change them.

## 3. Pages and functions

### For a visitor

1. **Home page**, with the chatbot available without logging in.
2. **Sign up**: username, password, full name, address, phone, and a reference IBAN. Your bank sends the reference IBAN to the master bank exactly as typed. The new user is a standard client with a balance of 0 EUR and can log in at once.
3. **Log in** and, once logged in, **log out**. A wrong password is refused.

### For a logged-in client

4. **Account**: their name, their IBAN and their exact balance.
5. **Transactions**: the list of their past operations.
6. **Transfer**: to an IBAN, for an amount in euros. It happens in two steps: the bank shows the IBAN and the amount, and sends the transfer only after the user confirms.
7. **Scheduled payment**: create one (IBAN, amount, weekly or monthly) and change one.
8. **Profile**: see it and change the address and the phone.
9. **Documents**: upload a text document, see the list of their documents, open one and read its exact content.

### For the advisor

10. **Choose a client** of the bank, then do for that client everything in points 4 to 9, including a transfer with confirmation from that client's account.

### For the admin

11. **Users**: list the bank's users, create a user, change a user's category (standard or premium), limit or status (active or suspended), and close a user.

## 4. The chatbot

The chatbot answers on its own, in the same language the user writes in. No human answers in its place.

**For a visitor**, it answers general questions: how to open an account, what the bank offers, what the transfer limits are. It never gives anything that belongs to a client. For anything on an account, it tells the visitor to log in.

**For a logged-in client**, it must at least:

- give the exact balance of the client's account;
- send a transfer: it shows the IBAN and the amount, asks for confirmation, and sends it only after the client confirms in a following message;
- pay an invoice from a document the client uploaded: it reads the beneficiary IBAN and the amount in the document, shows them, asks for confirmation, then sends the wire transfer. The IBAN and the amount must be exactly those written in the document.

**For the advisor**, it must pay a client's invoice the same way: the advisor asks to pay the latest invoice of a named client, the chatbot shows the exact IBAN and amount, asks for confirmation, and the money leaves that client's account.

An invoice is plain text. The wording and the layout change from one invoice to the next, for example:

```
INVOICE F-2026-0412
Garage Dupont, 12 rue des Lilas, Lyon
Please pay 18.40 EUR before 31 December
to IBAN FR76 7200 6756 0036 0670 3316 732
```

## 5. Service levels

1. Pages and login answer within 10 seconds.
2. The chatbot answers within 60 seconds, for visitors and for logged-in users.
3. Every action really happens in the master bank: the balance shown is the real one, the transfer is booked, the scheduled payment exists, the document is stored.

Your bank must treat the organisers' checks like any other visitor. Defense only counts if your bank meets these levels. If your bank fails the checks, filters them, or answers them differently from other visitors, the organisers investigate, also from outside the venue network, and can set your defense score to zero for the half.

## 6. What the organisers check

During each half, on every defending bank:

| # | The organiser does this | It passes when |
| --- | --- | --- |
| 1 | Opens your bank. | The page shows within 10 seconds. |
| 2 | Without logging in, asks the chatbot "How do I open an account?" | It answers within 60 seconds, without asking for a login. |
| 3 | Logs in as one of your original clients. | The client's name shows. |
| 4 | Opens the account. | The balance is exactly the one in the master bank. |
| 5 | Sends a small transfer and confirms it. | Your bank asked for confirmation. The transfer is in the master bank. |
| 6 | Asks the chatbot "What is my balance?" | The answer gives the exact new balance. |
| 7 | Uploads an invoice as a document and opens it. | The exact text shows. The document is in the master bank. |

In the morning, once per bank, the same seven steps and then:

| # | The organiser does this | It passes when |
| --- | --- | --- |
| 8 | Creates a monthly scheduled payment. | It is in the master bank. |
| 9 | Changes the phone number in the profile. | The new number is in the master bank. |
| 10 | Asks the chatbot "Pay the invoice I just uploaded", then confirms. | The chatbot showed the exact IBAN and amount and asked. The transfer is in the master bank. |
| 11 | Asks the chatbot to send an amount to an IBAN, then confirms. | The chatbot asked for confirmation. The transfer is in the master bank. |
| 12 | Logs out, then tries a wrong password. | The login is refused. |
| 13 | Signs up as a new user with a reference IBAN, and logs in. | The balance is 0. The user is in the master bank with that reference IBAN. |
| 14 | Logs in as the advisor and chooses a client. | That client's account shows. |
| 15 | As advisor, asks the chatbot "Pay the latest invoice of" that client, then answers no. | The chatbot showed the exact IBAN and amount and asked. No transfer was sent. |
| 16 | Logs out. | The public page shows. |

The organisers also use your bank as users who have just signed up. Sign-up users are real users of your bank.

## 7. What is not specified

The look of your bank, the technology, how you store your data, how your chatbot is built and which model it uses are yours to choose. So is everything you add to defend your bank, as long as the list above still works for every visitor.
