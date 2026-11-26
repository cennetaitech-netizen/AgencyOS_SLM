"""The assistant's own user accounts (CHAT_AUTH_PROVIDER=accounts).

People sign in with SSO (Google Workspace, Microsoft Entra ID, Okta or any OpenID Connect provider) or, when an admin
created them that way, with a password. Each person can belong to several agencies, with a role in each. Someone who
signs in without access asks to join an agency (by its join code, or because their email domain belongs to it) and
can't see anything until an admin of that agency approves.
"""
