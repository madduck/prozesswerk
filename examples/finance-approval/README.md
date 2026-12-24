# Finance approval: the process bundle

This folder holds the process: `bundle/process.bpmn`. It is a partial sample.
The engine cannot yet express some of the spec, so those parts are left out. The
list below says what is missing and why.

## What the bundle does

1. **Start.** Anyone in the group `Finance` can start a run. The start rule is
   `kind="group"` with the participant `finance`, which names the group
   `Finance`. The engine checks the rule when a start is requested (ADR-0035).
2. **Name people.** The starter names one to ten members of `Finance` in
   `people`, and one of them as `lead`. The form refuses anyone outside
   `Finance` or inactive, repeats, and a lead who is not in `people` (ADR-0092).
   The named people can see the run and get its notices.
3. **Submit link.** The lead submits one `url`. The form accepts only an `https`
   link with a host. It refuses user names and passwords in the link, spaces and
   control characters. The schema's `pattern` does this check.
4. **Vote.** Each person named in `people` gives a thumbs-up. The step is a
   voting step with `pw:quorum expr="all"` (ADR-0062). Each person counts once.
   The round stays open until everyone named has counted. Then it closes as
   `ok`, and the run completes (ADR-0040). The named people are the actors, so
   the lead also counts.

## What is not in the bundle

The engine cannot express these parts today. This sample does not add engine
features to work around them.

- **Majority, veto, notes, proxy votes, manual close and deadlines.** Not built.
  The vote in this bundle uses only `count` and `all` (ADR-0040). The spec's
  other voting rules stay planned.
- **Link checks from ADR-0082.** ADR-0082 requires the engine to check `https`,
  user information and the host at deploy and at submission. The code has none
  of these checks, and `format: "uri"` is not enforced (no `rfc3987` package is
  installed). Until the engine checks links, only the schema `pattern` guards
  the URL field.

## Create the group and run the sample

Follow the setup in the [root README](../../README.md#getting-started) and
[repository setup](../../docs/repository-setup.md) first. Then, as an
administrator:

1. Create the group: `pwk groups create Finance`.
2. Find the user IDs: `pwk users list`. Add each member with
   `pwk groups add USER_ID Finance`.
3. Deploying needs membership of `Designers` or `Administrators` (ADR-0035). Add
   the designer with `pwk groups add USER_ID Designers` if needed.
4. Zip the bundle from its folder:

   ```sh
   cd examples/finance-approval/bundle
   python3 -m zipfile -c /tmp/finance-approval.zip process.bpmn
   ```

5. Deploy it as a designer: `pwk definitions deploy /tmp/finance-approval.zip`.
   Note the definition ID from `pwk definitions list`.
6. Start a run as a `Finance` member: `pwk runs start DEFINITION_ID`.
7. Name people as the starter. Find the task with `pwk tasks list`, then run
   `pwk tasks show TASK_ID`. It gives the `head_seq` and the `candidates`, the
   `Finance` members to choose from. Submit the choice with
   `pwk tasks submit TASK_ID --head-seq N --data '{"people": ["USER_ID"], "lead": "USER_ID"}'`.
8. Submit the link as the lead. The lead finds the task with `pwk tasks list`,
   then reads its `head_seq` with `pwk tasks show TASK_ID`. Submit the link with
   `pwk tasks submit TASK_ID --head-seq N --data '{"url": "https://example.org/doc"}'`.
   The link must start with `https://`.
9. Each person named in `people` counts the vote. Find the task with
   `pwk tasks list`, then submit it with
   `pwk tasks submit TASK_ID --head-seq N`. Omit `--data`, because the vote has
   no form. The run completes after the last count.

## Webhook receiver (not connected)

`webhook_receiver.py` is a small receiver for the events of this process. It
uses only the Python standard library. It listens on `127.0.0.1` and appends one
JSON line for each payload to `/tmp/prozesswerk-webhooks.jsonl`. Each line holds
the time received, the `webhook-id`, `webhook-timestamp` and `webhook-signature`
headers, and the body. It replies 204, or 400 when the body is not JSON.

```sh
python3 examples/finance-approval/webhook_receiver.py --port 8765 \
  --output /tmp/prozesswerk-webhooks.jsonl
```

Limits:

- It does not verify `webhook-signature`. Do not use it as a real receiver.
- It has no size limit on request bodies.

The engine cannot send to it yet. Webhook delivery and bindings are planned, not
built. `src/prozesswerk` has no webhook code, and `docs/api.md` lists the
webhook routes as planned. Two more points block the binding:

- The process declaration is not specified. `docs/processes.md` says a
  definition names its webhooks and their event types, but gives no syntax.
- The engine refuses loopback addresses and requires TLS for webhooks
  (`docs/processes.md`, Notifications; ADR-0023). A binding to
  `http://127.0.0.1:8765/` would be refused. A real setup needs a TLS endpoint
  that forwards to this receiver. Whether the engine should allow loopback for
  local testing is a decision for the owner.
