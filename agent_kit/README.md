# agent_kit

Tool-policy helpers to harden an LLM agent against prompt injection.

## Wrap an existing tool dispatcher

```python
from pydantic import BaseModel
from agent_kit.policy import ToolPolicy, PolicyError

class SendMail(BaseModel):
    to: str
    body: str

policy = ToolPolicy({"send_mail": SendMail}, allowed_domains=["example.com"], confirm={"send_mail"})
plan = policy.plan(["send_mail"])   # fixed from the USER request, before reading any untrusted content

def dispatch(name, args, user_confirmed=False):
    try:
        return plan.call(name, args, lambda a: TOOLS[name](**a.model_dump()), confirmed=user_confirmed)
    except PolicyError as e:
        return f"blocked: {e}"
```

`fn` receives the validated pydantic model. Subdomains of allowed domains pass;
with no `allowed_domains`, any URL or email argument is rejected.

## Dual-LLM note

Run a quarantined model over untrusted content (web pages, emails). Its output is
stored under a variable such as `$VAR1` and only referenced by name in the
privileged model's plan; it is never fed back to the privileged model as
instructions.

## Scope of the domain check

Only `http(s)://` URLs and emails (`user@domain`) found in string arguments are
checked. Other forms (`ftp://`, protocol-relative `//host`, bare hostnames) are
NOT inspected; validate such fields in your pydantic model. URLs containing a
backslash or `user@` userinfo are rejected outright.
