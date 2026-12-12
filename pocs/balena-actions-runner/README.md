# balenaOS runner experiment

These files preserve the optional GitHub Actions runner and hosted balenaOS
VM experiments. They are not used by the AnyVM App, do not register a runner
by default and are not wired to automatic repository workflows.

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
