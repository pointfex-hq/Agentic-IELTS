# Login and register

**Purpose:** Authenticate a learner before accessing owned attempts and progress.

```text
+-----------------------------------------------+
| Agentic IELTS                                  |
| [Login] [Create account]                       |
| Display name [________________] (registration) |
| Email [________________]                       |
| Password [_____________]                       |
| [Continue]                                     |
+-----------------------------------------------+
```

**Elements:** login/register switch, display name for registration, email, password, inline validation, submit button, session-expired message and account recovery link if provided by the authentication flow.

**Primary action:** Authenticate and continue to the Test lobby.

**States:** loading: disable duplicate submission; validation: associate errors with fields; authentication error: generic message without exposing account details; session expired: return here after preserving a safe return destination.

**Exam limits:** None; attempt ownership is enforced by authentication under §7 and §13.

**Accessibility:** Real labels, autocomplete metadata, described validation messages, keyboard-visible focus, and no reliance on placeholder text as a label.
