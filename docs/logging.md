# Logging and Diagnostics

Logs are part of the runtime contract. A reported failure should include one session directory that explains what My AI detected, selected and started, without collecting user data.

## Runtime Layout

```text
logs/
  2026-12-25T12-34-56Z-abc123/
    launcher.log
    hardware.json
    selection.json
    versions.json
    error.json                 # only when startup or shutdown fails
  latest.json                  # pointer to the last session
```

All My AI runtime logs use the same session root. The launcher prints the relative session path on startup and on failure. Diagnostic sessions are local files; My AI never uploads them automatically.

## Source-Level Field Policy

The logger only receives explicitly allowed fields generated at the source. It does not capture raw child-process stdout/stderr, arbitrary exception messages, environment variables or file paths. This avoids relying on post-hoc redaction.

The saved hardware report may contain only ordinary setup metadata:

- OS family and architecture
- CPU vendor/model if needed for troubleshooting and core count
- GPU vendor/model, VRAM, driver version and free VRAM
- Total and available DRAM
- Runtime disk capacity, free space and coarse media type
- Component versions, model profile and exit codes

The report must not contain host names, user names, serial numbers, MAC addresses, full paths, disk device names/models, prompts, responses, document contents, tokens or environment variables.

## Session Contents

Each launch records:

1. Session ID, start/end time and launcher version.
2. Ordinary hardware report from the allow-listed fields above.
3. Available model profiles and selected model profile.
4. Component versions and package verification result.
5. Backend startup, health check and exit code.
6. OpenCode startup, provider status and exit code.

Raw `llama-server` and OpenCode output is not written into the shareable session by default. CI smoke tests set `MYAI_DEBUG=1` for synthetic runs so the job artifact includes raw logs and failure details.

## Retention and Collection

- Keep the newest sessions by default and enforce a bounded log size.
- Never delete the current or failed session during error handling.
- Provide a future `collect-diagnostics` command that creates a local zip after showing its file list.
- Never upload user logs automatically.

## Failure Handling

On failure, the launcher must:

1. Write a fixed error code and phase to `error.json`.
2. Flush and close the lifecycle log.
3. Keep the session directory.
4. Show the session path and main error code to the user.
5. Attempt child-process cleanup without deleting diagnostics.

## CI

GitHub Actions writes the target hardware report and selected model to the job summary. It uploads the allow-listed diagnostic files, failed smoke-test reports, and opt-in raw logs with `if: always()`. CI runs use synthetic test prompts and no user data.
