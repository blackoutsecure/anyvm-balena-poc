# balenaOS runner experiment

These files preserve the optional GitHub Actions runner and hosted balenaOS
VM experiments. They are not used by the AnyVM App and are not wired to
automatic runner registration or self-hosted repository jobs.

The [Runner image checks](../../.github/workflows/runner-checks.yml)
workflow runs on runner-source/workflow changes, weekly and manually. It builds
the image on native AMD64 and ARM64 GitHub-hosted runners,
checks its version and confirms invalid registration inputs fail without
network access. It does not register a runner, need a registration token or
contact a fleet. Core CI also checks the shell syntax, Compose configuration
and candidate selection/extraction fixtures.

Run the same image smoke check locally on a matching Linux Docker host:

```sh
docker build --tag anyvm-runner:smoke pocs/balena-actions-runner
bash pocs/balena-actions-runner/test-image.sh anyvm-runner:smoke amd64
```

Use `arm64` on an ARM64 host. Run these commands from the repository root.
The smoke check leaves the built image for deliberate cleanup.

`Dockerfile`, `docker-compose.yml` and `entrypoint.sh` build and run the
historical runner image. Use only a disposable device, a separately reviewed
runner policy and a short-lived registration token. Do not run untrusted
workflows on a runner with physical devices or durable secrets.

The hosted comparison needs a trusted Linux AMD64 runner with KVM, QEMU/OVMF,
Docker, mtools, Node and balena CLI, a verified `balena.img` in `RUNNER_TEMP`,
and a reviewed balena Supervisor checkout. `test-hosted-vm.sh` runs the
comparison; `test-guest-engine.sh` and `test-supervisor-build.sh` cover the
individual checks. Use isolated test workloads with no fleet credentials.

For candidate images, `select-image-source.sh` distinguishes the released
baseline from explicit candidate inputs. `download-candidate.sh` verifies
the source run's repository, commit and success and requires the exact
`balena-os-candidate-x64` artifact and matching SHA-256. Run those steps
manually only with read access to the intended repository's Actions data.
The artifact extraction and candidate selection/verification are exercised
by the [fixture tests](../../tests/test_candidate_image.py).
