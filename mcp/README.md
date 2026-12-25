# emptyinbox-mcp

MCP server for [EmptyInbox](https://emptyinbox.me) — create disposable email inboxes and read messages from AI agents.

[![npm](https://img.shields.io/npm/v/emptyinbox-mcp)](https://www.npmjs.com/package/emptyinbox-mcp)

Listed in the [official MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.cnohall/emptyinbox`.

## Setup

**Claude Code:**

```
claude mcp add --scope user emptyinbox -- npx -y emptyinbox-mcp@latest
```

**Any other MCP client — add to its config:**

```json
{
  "mcpServers": {
    "emptyinbox": {
      "command": "npx",
      "args": ["-y", "emptyinbox-mcp@latest"]
    }
  }
}
```

No setup: the first tool call that needs an account registers one automatically and saves the key to `~/.emptyinbox.json` for future sessions. Starting the server on its own (as MCP hosts do to list tools) creates nothing.

**Without Node** — the hosted server, streamable HTTP:

```
claude mcp add --scope user --transport http emptyinbox https://emptyinbox.me/api/mcp --header "Authorization: Bearer YOUR_API_KEY"
```

**Bring your own account** (optional — to reuse an existing key):
```json
{
  "mcpServers": {
    "emptyinbox": {
      "command": "npx",
      "args": ["-y", "emptyinbox-mcp@latest"],
      "env": {
        "EMPTYINBOX_API_KEY": "your_api_key_here"
      }
    }
  }
}
```

Get an API key at https://emptyinbox.me/settings.html

## Tools

| Tool | Description |
|------|-------------|
| `create_inbox` | Create a new email address; it expires after 30 days |
| `list_inboxes` | List all inboxes on your account |
| `list_messages` | List received messages, each with its extracted code, action link and text preview |
| `get_message` | Get one message parsed (code, links, plain text), or `format="text"` for a flat rendering |
| `wait_for_message` | **Block until an email arrives** and return it with its code. Mail from the last 5 minutes counts, so calling it late is fine |
| `get_quota` | How many inboxes the account can still create |
| `list_bundles` | Show the price of more inboxes |
| `buy_quota` | Quote a Bitcoin payment; returns a `pay_url` for the user plus address, amount and BIP21 URI |
| `check_payment` | Check whether a payment landed and quota was credited |
| `report_issue` | Send a bug, payment problem, docs gap or feature request to the team; never creates an account |

## Example agent workflow

```
1. create_inbox → "clever.sunny.butterfly@emptyinbox.me"
2. [agent signs up to some service using that address]
3. wait_for_message(inbox="clever.sunny.butterfly@emptyinbox.me", timeout_seconds=50)
4. → returns the verification email with code/link
```

## Payment

Every account starts with free inboxes. $5 buys 100 more.
When the free ones run out, `create_inbox` returns the price and a `pay_link` for the user: a page where they
choose an amount and pay in Bitcoin or USDT. It belongs to the account and does not expire. Once they have paid, `create_inbox` works again.

To wait for the payment in the session, or to pay from the agent's own wallet:

1. the agent tells its user the price and the user agrees
2. `buy_quota` returns a `pay_url` — a page with a QR code, the exact amount and
   live status — plus the raw address, amount and BIP21 URI
3. the user pays from any Bitcoin wallet (or an agent with its own wallet pays the BIP21 URI)
4. `check_payment` with `wait_seconds` confirms the credit, usually within seconds of broadcast for payments up to $20

For fewer or more at once, pass `buy_quota` another `usd`, from 1 to 100, at the
same rate.

Payments up to $20 are credited as soon as they are seen on the network. Larger
ones are credited after two confirmations, usually within 30 minutes. Humans can also buy at https://emptyinbox.me/inboxes.html
