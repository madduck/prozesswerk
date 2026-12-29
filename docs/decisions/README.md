# Architecture decision records

Decisions that shape `prozesswerk` are recorded here, one file each. Specs in
`docs/` describe the design. These records explain why it is that way.

## Rules

- Every decision that changes behaviour, data, dependencies or security has a
  record.
- When a decision changes, update its record and add a line to its History. Do
  not delete history.
- Set Status to `Superseded by ADR-NNNN` when a new record replaces it, and
  create the new record.
- A spec that depends on a record links to it. Specs do not restate the record's
  decision in a way that could drift.
- Use `docs/decisions/TEMPLATE.md` for new records and number them in sequence.

## Index

| Record                                                          | Title                                             | Status                                                                        |
| --------------------------------------------------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------- |
| [0001](0001-engine-issued-sessions.md)                          | Engine-issued sessions                            | Accepted                                                                      |
| [0002](0002-identity-keyed-on-issuer-and-subject.md)            | Identity keyed on issuer and subject              | Accepted                                                                      |
| [0003](0003-group-membership-sources-and-oidc-sync.md)          | Group membership sources and OIDC sync            | Accepted                                                                      |
| [0004](0004-optional-local-accounts.md)                         | Optional local accounts                           | Accepted                                                                      |
| [0005](0005-seamless-oidc-login.md)                             | Seamless OIDC login                               | Accepted                                                                      |
| [0006](0006-token-lifetime-and-revocation-checkpoint.md)        | Token lifetime and revocation checkpoint          | Accepted                                                                      |
| [0007](0007-hs256-for-engine-tokens.md)                         | HS256 for engine tokens                           | Accepted                                                                      |
| [0008](0008-no-admin-endpoint-for-session-revocation-yet.md)    | No admin endpoint for session revocation yet      | Superseded by ADR-0046. Was: Accepted                                         |
| [0009](0009-administrators-group-and-bootstrap.md)              | Administrators group and bootstrap                | Accepted                                                                      |
| [0010](0010-cli-libraries-and-configuration.md)                 | CLI libraries and configuration                   | Accepted                                                                      |
| [0011](0011-cli-authentication.md)                              | CLI authentication                                | Accepted                                                                      |
| [0012](0012-cli-and-api-stay-in-sync.md)                        | CLI and API stay in sync                          | Accepted                                                                      |
| [0013](0013-event-log-as-the-source-of-truth.md)                | Event log as the source of truth                  | Accepted                                                                      |
| [0014](0014-immutable-versioned-definitions.md)                 | Immutable, versioned definitions                  | Accepted                                                                      |
| [0015](0015-bpmn-execution-with-spiffworkflow.md)               | BPMN execution with SpiffWorkflow                 | Accepted, CEL and replay probes passed                                        |
| [0016](0016-cel-for-conditions-expressions-and-quorum.md)       | CEL for conditions, expressions and quorum        | Accepted                                                                      |
| [0017](0017-actor-resolution-and-quorum.md)                     | Actor resolution and quorum                       | Accepted                                                                      |
| [0018](0018-approval-rounds-data-policy-and-rejection.md)       | Approval rounds, data policy and rejection        | Partly superseded by ADR-0040 and ADR-0041                                    |
| [0019](0019-step-urls-and-task-access.md)                       | Step URLs and task access                         | Partly superseded by ADR-0047 (the step URL is no longer built by the engine) |
| [0020](0020-pgqueuer-for-background-jobs.md)                    | PgQueuer for background jobs                      | Accepted, atomic enqueue and worker recovery verified                         |
| [0021](0021-service-tasks-retry-policies-and-parking.md)        | Service tasks, retry policies and parking         | Accepted                                                                      |
| [0022](0022-escalation-instead-of-deadlines.md)                 | Escalation instead of deadlines                   | Superseded by `0022-escalation-via-boundary-timers.md`                        |
| [0022](0022-escalation-via-boundary-timers.md)                  | Escalation via boundary timer events              | Accepted, strategy catalogue pending                                          |
| [0023](0023-notifications-email-and-signed-webhooks.md)         | Notifications: email and signed webhooks          | Accepted                                                                      |
| [0024](0024-data-separated-from-events-redaction-on-absence.md) | Data separated from events, redaction on absence  | Accepted                                                                      |
| [0025](0025-scale-availability-and-deployment.md)               | Scale, availability and deployment                | Accepted                                                                      |
| [0026](0026-svelte-ui-with-live-updates-over-websockets.md)     | Svelte UI with live updates over WebSockets       | Accepted                                                                      |
| [0027](0027-buy-first-build-on-spiffworkflow.md)                | Buy first: build on SpiffWorkflow                 | Accepted                                                                      |
| [0028](0028-calendar-time-deadlines.md)                         | Calendar-time deadlines                           | Accepted                                                                      |
| [0029](0029-closed-outcome-vocabulary.md)                       | Closed outcome vocabulary                         | Accepted                                                                      |
| [0030](0030-no-sweeper-no-run-lease.md)                         | No sweeper and no run lease                       | Accepted                                                                      |
| [0031](0031-database-enforced-vocabularies.md)                  | Database-enforced vocabularies and loud writes    | Accepted                                                                      |
| [0032](0032-form-validation-blank-is-unanswered.md)             | Form validation: blank is unanswered              | Accepted                                                                      |
| [0033](0033-designer-modeler-with-bpmn-js.md)                   | Designer modeler with bpmn-js                     | Accepted                                                                      |
| [0034](0034-one-engine-per-organisation.md)                     | One engine per organisation                       | Accepted                                                                      |
| [0035](0035-definition-deployment-and-start-authorisation.md)   | Definition deployment and start authorisation     | Accepted                                                                      |
| [0036](0036-kickoff-data.md)                                    | Kickoff data at run start                         | Accepted                                                                      |
| [0037](0037-submissions-per-round.md)                           | Submissions per activation                        | Accepted                                                                      |
| [0038](0038-reverting-an-instance.md)                           | Reverting and reopening a run                     | Accepted                                                                      |
| [0039](0039-irreversible-service-tasks.md)                      | Irreversible service tasks                        | Accepted                                                                      |
| [0040](0040-votes-quorum-and-round-closing.md)                  | Votes, quorum and round closing                   | Accepted                                                                      |
| [0041](0041-proxy-votes-and-owner-overrides.md)                 | Proxy votes and owner overrides                   | Accepted                                                                      |
| [0042](0042-unknown-outcome-of-a-service-call.md)               | Unknown outcome of a service call                 | Accepted                                                                      |
| [0043](0043-system-audit-log.md)                                | System audit log                                  | Accepted                                                                      |
| [0044](0044-one-round-per-activation.md)                        | At most one voting round per activation           | Accepted                                                                      |
| [0045](0045-api-conventions.md)                                 | API conventions                                   | Accepted                                                                      |
| [0046](0046-session-revocation-endpoint.md)                     | Session revocation endpoint                       | Accepted                                                                      |
| [0047](0047-engine-knows-no-ui.md)                              | The engine knows no UI                            | Accepted                                                                      |
| [0048](0048-definition-bundles-and-templates.md)                | Definition bundles and notification emails        | Accepted                                                                      |
| [0049](0049-declared-webhooks-and-deployment-bindings.md)       | Declared webhooks and deployment bindings         | Accepted                                                                      |
| [0050](0050-notification-retention.md)                          | Notification retention                            | Accepted                                                                      |
| [0051](0051-process-vocabulary.md)                              | Process vocabulary                                | Accepted                                                                      |
| [0052](0052-declared-actors.md)                                 | Declared actors                                   | Accepted                                                                      |
| [0053](0053-postgresql-only-through-sqlalchemy.md)              | PostgreSQL only, through SQLAlchemy               | Accepted                                                                      |
| [0054](0054-encryption-key-from-secret-store.md)                | Encryption key from the deployment secret store   | Accepted                                                                      |
| [0055](0055-availability-and-recovery-targets.md)               | Availability and recovery targets                 | Accepted                                                                      |
| [0056](0056-cel-library.md)                                     | CEL library                                       | Dependency approved, technical evaluation in progress                         |
| [0057](0057-golden-runs-as-python-tests.md)                     | Golden runs as Python tests with inline snapshots | Accepted                                                                      |
| [0058](0058-refresh-credentials.md)                             | Separate engine and provider refresh credentials  | Accepted                                                                      |
| [0059](0059-story-baseline.md)                                  | Temporary story baseline                          | Accepted                                                                      |
| [0060](0060-postgresql-roles.md)                                | Separate PostgreSQL ownership from runtime access | Accepted                                                                      |
| [0061](0061-uvicorn.md)                                         | Serve FastAPI with Uvicorn                        | Accepted                                                                      |
| [0062](0062-task-completion.md)                                 | Coordinate work independently of voting           | Accepted                                                                      |
| [0064](0064-sibling-origin-browser-clients.md)                  | Credentialed CORS for sibling origins             | Accepted                                                                      |
| [0065](0065-guest-assignments.md)                               | Invitations for one specific guest assignment     | Accepted                                                                      |
| [0066](0066-deliverables.md)                                    | Share named fields, not whole runs                | Accepted                                                                      |
| [0067](0067-local-administration.md)                            | Local account and group administration            | Accepted                                                                      |
| [0068](0068-local-oidc-callback.md)                             | Opt-in HTTP OIDC callback for localhost           | Accepted                                                                      |
| [0069](0069-local-development-database.md)                      | Name the local development database               | Accepted                                                                      |
| [0070](0070-cli-command-name.md)                                | Name the CLI command `pwk`                        | Accepted                                                                      |
| [0071](0071-participants-see-who-a-run-waits-on.md)             | Participants see who a run waits on               | Accepted                                                                      |
| [0072](0072-run-change-notices-over-postgresql-notify.md)       | Run change notices over PostgreSQL NOTIFY         | Accepted                                                                      |
| [0073](0073-problem-type-uris.md)                               | Problem type URIs                                 | Accepted                                                                      |
| [0074](0074-hidden-runs-return-404.md)                          | Hidden runs and tasks return 404                  | Accepted                                                                      |
| [0075](0075-team-queue-within-run-visibility.md)                | Team queue within run visibility                  | Accepted                                                                      |
| [0076](0076-public-sign-in-methods.md)                          | Public sign-in methods                            | Accepted                                                                      |
| [0077](0077-account-deactivation.md)                            | Account deactivation                              | Accepted                                                                      |
| [0078](0078-local-password-change.md)                           | Local password change                             | Accepted                                                                      |
| [0079](0079-start-forms-and-startable-definitions.md)           | Start forms and startable definitions             | Accepted                                                                      |
| [0080](0080-participants-rename-slots.md)                       | Participants replace slots                        | Accepted                                                                      |
| [0081](0081-attachments-on-submissions.md)                      | Attachments on task submissions                   | Superseded by ADR-0082                                                        |
| [0082](0082-links-to-external-documents.md)                     | Links to external documents on submissions        | Accepted                                                                      |
| [0083](0083-administrator-proxy-submissions.md)                 | Administrator proxy submissions                   | Accepted                                                                      |
| [0084](0084-group-deletion-and-definition-downloads.md)         | Group deletion and definition downloads           | Accepted                                                                      |
| [0085](0085-account-reactivation.md)                            | Account reactivation                              | Accepted                                                                      |
| [0086](0086-display-name-changes.md)                            | Display name changes                              | Accepted                                                                      |
| [0087](0087-cancelling-and-archiving-runs.md)                   | Cancelling and archiving runs                     | Accepted                                                                      |
| [0088](0088-plain-bpmn-uploads.md)                              | Plain BPMN uploads                                | Accepted                                                                      |
| [0089](0089-localhost-http-origin.md)                           | Accept listed HTTP origins on localhost           | Accepted                                                                      |
| [0090](0090-password-minimum-length.md)                         | Configurable password minimum length              | Accepted                                                                      |
| [0091](0091-oversight-run-notices.md)                           | Oversight users receive run change notices        | Accepted                                                                      |
| [0092](0092-participant-selection.md)                           | Participant selection and later actors            | Accepted                                                                      |
| [0093](0093-webhook-declarations-bindings-and-delivery.md)      | Webhook declarations, bindings and delivery       | Accepted                                                                      |
| [0094](0094-webhook-retries.md)                                 | Webhook delivery retries                          | Accepted                                                                      |
| [0095](0095-dev-localhost-flag.md)                              | One development flag for localhost HTTP           | Accepted                                                                      |
| [0096](0096-secrets-key-ring.md)                                | Separate secrets key ring for webhook bindings    | Accepted                                                                      |
| [0097](0097-keyset-paging-for-task-lists.md)                    | Keyset paging for task lists                      | Accepted                                                                      |
| [0098](0098-deadline-order-for-task-lists.md)                   | Deadline order for task lists                     | Accepted                                                                      |
| [0099](0099-downgrades-for-development.md)                      | Downgrades are for development and tests          | Accepted                                                                      |
| [0100](0100-keyset-paging-for-admin-and-run-lists.md)           | Keyset paging for user, group and run lists       | Accepted                                                                      |
| [0101](0101-step-names-in-deliverables.md)                      | Step names in a run's deliverables                | Accepted                                                                      |
| [0102](0102-run-names-set-by-the-starter.md)                    | Run names set by the starter                      | Accepted                                                                      |
| [0103](0103-deadlines-on-user-tasks.md)                         | Deadlines on user tasks                           | Accepted                                                                      |
| [0104](0104-callback-from-the-ui.md)                            | OIDC callback sent by the browser                 | Accepted                                                                      |
| [0105](0105-compose-for-the-database.md)                        | PostgreSQL with Docker Compose                    | Accepted                                                                      |
| [0106](0106-early-visibility-for-declared-people.md)            | Declared people see a run before their step opens | Accepted                                                                      |
| [0107](0107-modeler-output-in-definitions.md)                   | Modeler output in definitions                     | Accepted                                                                      |
| [0108](0108-editing-from-a-base-version.md)                     | Editing from a base version                       | Accepted                                                                      |
| [0109](0109-appointees.md)                                      | People picked for a run are appointees            | Accepted                                                                      |
| [0110](0110-people-in-start-forms.md)                           | Picking people in a start form                    | Accepted                                                                      |
| [0111](0111-start-values-as-inputs.md)                          | Later steps read declared start values            | Accepted                                                                      |
| [0112](0112-shared-webhooks-and-step-filters.md)                | Shared webhooks and step filters                  | Accepted                                                                      |
| [0113](0113-date-defaults.md)                                   | Date defaults on forms                            | Accepted                                                                      |
| [0114](0114-participant-directory.md)                           | Designers read a directory of logins and groups   | Accepted                                                                      |
| [0115](0115-people-lists-as-participants.md)                    | People lists as participants                      | Accepted                                                                      |
| [0116](0116-own-password-change.md)                             | Own password change and the local-password flag   | Accepted                                                                      |
| [0117](0117-schemas-outside-the-api-package.md)                 | Shared schemas live outside the API package       | Accepted                                                                      |
| [0118](0118-user-language.md)                                   | An account holds its owner’s language             | Accepted                                                                      |
| [0119](0119-interface-preferences.md)                           | Interfaces store opaque settings per person       | Accepted                                                                      |
| [0120](0120-engine-in-containers.md)                            | Run the engine in containers                      | Accepted                                                                      |
| [0121](0121-process-icons.md)                                   | Process icons as opaque names                     | Accepted                                                                      |
| [0122](0122-failed-single-sign-on.md)                           | Where a browser goes when single sign-on fails    | Accepted                                                                      |
| [0123](0123-progress-of-a-run.md)                               | Everyone on a run sees its whole progress         | Accepted                                                                      |
| [0124](0124-reverts-set-work-aside.md)                          | A revert sets work aside, and can be undone       | Accepted                                                                      |
| [0125](0125-due-dates-that-inform.md)                           | Due dates that only inform                        | Accepted, amended by ADR-0131                                                 |
| [0126](0126-form-defaults.md)                                   | Defaults and fixed values in forms                | Accepted                                                                      |
| [0127](0127-outcomes-choose-the-path.md)                        | How a step ends chooses the path                  | Accepted                                                                      |
| [0128](0128-archived-processes.md)                              | Archiving processes                               | Accepted                                                                      |
| [0129](0129-abstaining-and-closing-by-hand.md)                  | Abstaining, and closing a vote by hand            | Accepted                                                                      |
| [0130](0130-times-in-forms.md)                                  | Times of day in forms                             | Accepted                                                                      |
| [0131](0131-escalation-strategies.md)                           | Escalation when a due date passes                 | Accepted                                                                      |
| [0132](0132-due-dates-of-votes.md)                              | A due date can close a vote                       | Accepted                                                                      |
| [0133](0133-docker-hub-images-from-ci.md)                       | Publish engine images to Docker Hub from CI       | Accepted                                                                      |
| [0134](0134-pypi-from-version-tags.md)                          | Publish the package to PyPI from version tags     | Accepted                                                                      |
| [0135](0135-version-from-git-tags.md)                           | Take the version from git tags with hatch-vcs     | Accepted                                                                      |
| [0136](0136-environment-variable-names.md)                      | Names of environment variables                    | Accepted                                                                      |
| [0137](0137-process-xml-for-every-reader.md)                    | Process XML for every signed-in user              | Accepted                                                                      |
