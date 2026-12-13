#!/usr/bin/env ruby
require "cgi"
require "fileutils"
require "json"
require "optparse"
require "yaml"
require_relative "marketplace-manifests"

root = File.expand_path("..", __dir__)
lab = "labs/freebsd"
canonical = "https://github.com/blackoutsecure/anyvm-balena-poc"
options = { runtime: "anyvm", kind: "app", ref: "main", hardware: false }
parser = OptionParser.new do |args|
  args.banner = "Usage: ruby scripts/package-marketplace.rb --repository URL --output .work/PATH [options]"
  args.on("--runtime NAME", %w[freebsd anyvm]) { |value| options[:runtime] = value }
  args.on("--kind NAME", %w[app block]) { |value| options[:kind] = value }
  args.on("--arch NAME", %w[amd64 arm64], "Default: arm64 for AnyVM, amd64 for the legacy lab") { |value| options[:arch] = value }
  args.on("--repository URL") { |value| options[:repository] = value }
  args.on("--ref REF") { |value| options[:ref] = value }
  args.on("--output PATH") { |value| options[:output] = value }
  args.on("--hardware-sidecar") { options[:hardware] = true }
end

begin
  parser.parse!
  raise ArgumentError, parser.banner unless ARGV.empty? && options[:repository] && options[:output]
  repository = options[:repository].delete_suffix("/")
  match = /\Ahttps:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\z/.match(repository)
  raise ArgumentError, "repository must be a canonical HTTPS GitHub owner/repo URL" unless match
  if match.captures.any? { |part| %w[. ..].include?(part) || part.end_with?(".git") }
    raise ArgumentError, "repository must name an owner and repository without .git suffix"
  end
  raise ArgumentError, "ref must be a branch, tag or commit without slashes" unless /\A[A-Za-z0-9][A-Za-z0-9_.-]*\z/.match?(options[:ref])
  output = File.expand_path(options[:output])
  unless output.start_with?(File.join(root, ".work") + File::SEPARATOR)
    raise ArgumentError, "output must be a new directory inside this worktree's .work/"
  end
  ancestor = root
  output.delete_prefix(root + File::SEPARATOR).split(File::SEPARATOR).each do |part|
    ancestor = File.join(ancestor, part)
    raise ArgumentError, "output path must not traverse symlinks" if File.symlink?(ancestor)
  end
  raise ArgumentError, "output exists; no files were overwritten" if File.exist?(output) || File.symlink?(output)

  anyvm = options[:runtime] == "anyvm"
  options[:arch] ||= anyvm ? "arm64" : "amd64"
  if repository.downcase == canonical && !anyvm
    raise ArgumentError, "the canonical repository root is the AnyVM App; use a separate source for this export"
  end
  if anyvm && options[:hardware]
    raise ArgumentError, "the hardware sidecar/guest client is currently a FreeBSD x86-only experiment"
  end
  if !anyvm && options[:arch] != "amd64"
    raise ArgumentError, "the default FreeBSD service supports amd64 guests only; use --runtime anyvm for arm64"
  end
  MarketplaceManifests.sync(root, check: true) if anyvm
  manifest_path = anyvm ? "balena-#{options[:kind]}.yml" : "#{lab}/balena.yml"
  manifest = YAML.safe_load(File.read(File.join(root, manifest_path)))
  if anyvm
    arch = options[:arch] == "arm64" ? "aarch64" : "amd64"
    manifest["name"] += arch == "aarch64" ? " (ARM64)" : " (x64)"
    devices = JSON.parse(File.read(File.join(root, "tests/balena-device-types.json")))
    manifest.fetch("data")["defaultDeviceType"] = "generic-#{arch}"
    manifest.fetch("data")["supportedDeviceTypes"] = devices.fetch(arch)
  end
  manifest["type"] = options[:kind] == "block" ? "sw.block" : "sw.application"
  if !anyvm && options[:kind] == "block"
    manifest.delete("joinable")
    manifest.delete("post-provisioning")
    manifest.fetch("data").delete("applicationEnvironmentVariables")
  end
  logo_file = anyvm ? "logo.png" : "logo.svg"
  logo = if anyvm && repository.downcase == canonical
           manifest.fetch("assets").fetch("logo")
         else
           { "type" => "blob.asset",
             "data" => { "url" => "https://raw.githubusercontent.com/#{match[1]}/#{match[2]}/#{options[:ref]}/#{logo_file}" } }
         end
  manifest["assets"] = {
    "repository" => { "type" => "blob.asset", "data" => { "url" => repository } },
    "logo" => logo,
  }
  files = %w[scripts/qmp-command.py scripts/lib/balena.py logo.svg .dockerignore]
  files += if anyvm
            %w[Dockerfile.anyvm.template container/install-anyvm-packages.sh
               container/anyvm.py container/anyvm_catalog.py container/anyvm_images.py
               scripts/anyvm-health.py scripts/anyvm-profile.py logo.png]
          else
            %w[Dockerfile container/entrypoint.sh
               scripts/state.py scripts/guest-config.py scripts/balena-update-lock.py
               scripts/hardware-sidecar.py scripts/setup.sh scripts/fetch-image.sh
               scripts/prepare-image.sh scripts/launch-vm.sh scripts/health-check.sh
               scripts/shutdown-vm.sh scripts/cleanup.sh scripts/state.sh
               scripts/lib/common.sh scripts/lib/runtime.sh
               config/images.env config/operations.env.example
               config/cloud-init/user-data config/cloud-init/meta-data
               config/cloud-init/network-config config/cloud-init/hardware-client.sh]
               .map { |relative| "#{lab}/#{relative}" }
          end
  FileUtils.mkdir_p(output)
  files.each do |relative|
    destination = File.join(output, relative)
    FileUtils.mkdir_p(File.dirname(destination))
    FileUtils.cp(File.join(root, relative), destination)
  end
  compose = YAML.safe_load(File.read(File.join(root, anyvm ? "docker-compose.yml" : "#{lab}/docker-compose.yml")))
  unless anyvm
    hardware = YAML.safe_load(File.read(File.join(root, lab, "docker-compose.hardware.yml")))
    hardware.fetch("services").fetch("hardware").fetch("build")["context"] = "."
    File.write(File.join(output, "docker-compose.hardware.yml"), YAML.dump(hardware))
  end
  if options[:hardware]
    hardware.fetch("services").each do |name, service|
      if compose.fetch("services").key?(name)
        raise ArgumentError, "unexpected hardware overlay" unless name == "freebsd" && service.keys == ["volumes"]
        compose.fetch("services").fetch(name).fetch("volumes").concat(service.fetch("volumes"))
      else
        compose.fetch("services")[name] = service
      end
    end
    compose.fetch("volumes").merge!(hardware.fetch("volumes"))
  end
  service = compose.fetch("services").fetch(anyvm ? "anyvm" : "freebsd")
  service.fetch("build")["context"] = "."
  if anyvm
    service.fetch("labels")["io.balena.features.requires.arch.sw"] = arch
    service.fetch("environment")["ANYVM_GUEST_ARCH"] = arch
  end
  File.write(File.join(output, "docker-compose.yml"), YAML.dump(compose))
  File.write(File.join(output, "balena.yml"), YAML.dump(manifest))
  instructions = if options[:kind] == "app"
                   device_type = CGI.escape(manifest.fetch("data").fetch("defaultDeviceType"))
                   "[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=#{CGI.escape(repository)}&defaultDeviceType=#{device_type})"
                 else
                   "Create a private balena Block, build this source, and copy its immutable image reference from balenaHub after acceptance."
                 end
  File.write(File.join(output, "README.md"), <<~README)
    # #{manifest.fetch("name")}

    #{manifest.fetch("description")}

    #{instructions}

    Source and operational contract: #{canonical}

    This is a staged build context, not a published or supported release.
    The selected #{options[:kind]} manifest is staged as `balena.yml` at this
    project's root. Push this directory to a separate balena #{options[:kind] == "block" ? "Block" : "App fleet"};
    the App and Block can share the same source repository without replacing
    its root App manifest. Deployment and logo URLs require the approved
    source/ref to be publicly readable. A Deploy button fetches repository
    source, not this staged directory or a pinned Hub release.
    #{anyvm ? <<~ANYVM : "This historical FreeBSD lab requires native x86-64 KVM and is separate from the maintained AnyVM App."}
    ## Quick start

    Set these `anyvm` service variables in balenaCloud:

    ```env
    ANYVM_OS=debian
    ANYVM_ENABLE_EXPERIMENTAL=1
    ```

    The adapter downloads and verifies a ready-to-boot image from AnyVM's pinned
    builder for #{options[:arch]}. No image preparation or URL is needed.
    Stock health checks QEMU, not applications inside the guest.
    Use a fresh volume when selecting a different OS.

    ### Custom images (optional)

    Bring a reviewed, installed standalone #{options[:arch]} qcow2, not an ISO,
    compressed archive or board-specific disk. The guest must already provide
    networking, [HTTP readiness and ACPI shutdown](#{canonical}#guest-readiness-and-shutdown).
    No guest is bundled or automatically installed.

    With Python 3 and `qemu-img` on your workstation:

    ```sh
    python3 scripts/anyvm-profile.py /path/to/guest.qcow2 \\
      --url https://images.example.org/guest.qcow2 \\
      --os debian --release 13 --arch #{options[:arch]} \\
      --set ANYVM_MEMORY_MB=768 --set ANYVM_CPUS=1 > .env.anyvm
    ```

    Replace the example path/URL and select the profile matching your image.
    The helper validates the local qcow2 and calculates its size and SHA-512.
    It does not upload, install or verify the provenance of the image.
    Add the printed values as service variables for `anyvm` in balenaCloud;
    set `ANYVM_ENABLE_EXPERIMENTAL=1` last. The file is not auto-imported.
    Use a matching Linux/KVM host with usable `/dev/kvm` and sufficient resources.

    The adapter verifies the downloaded base, creates writable guest state,
    validates AnyVM's public headless JSON command and supervises QEMU directly.
    Look for `AnyVM guest readiness verified` in the service logs.
    A Block consumer must supply the service's `/data` volume, tmpfs mounts,
    device mapping, resource limits and stop grace from the exported Compose
    contract; the image alone does not provide those settings.

    ## Configure and operate

    - `--list --json` lists the shared catalog; it is not a boot certification.
    - `--variables --json` lists accepted variables. Add optional settings with
      repeated `--set ANYVM_NAME=VALUE`; unsupported/duplicate settings fail.
    - Persistent guest state is the default. `--state-mode temporary` creates a
      fresh overlay and firmware on the supplied 256 MiB tmpfs each start;
      the base cache stays on disk. Memory usage and guest writes are bounded.
    - CPU/RAM variables do not raise Compose resource caps. Set application port
      forwards explicitly; container loopback is the default, not LAN exposure.
    - Seeds require a separate read-only mount and SHA-512. `--balena-context`
      prints allowlisted local identity; it does not inject credentials or
      arbitrary balena variables. No physical hardware is passed into guests.
    - Stop before backing up the whole volume. Restore/test a copy at `/data`.
      A new OS/image/profile needs a separate volume; release rollback does
      not undo guest writes. No automatic backup or guest update is provided.

    See the [test guide](#{canonical}#development-and-tests) for what CI covers.
    ARM64 and other catalog guests remain experimental; qualify your exact
    device/image combination before relying on it.
    ANYVM
    #{options[:hardware] ? "The hardware service is included but disabled. Provision a separate mTLS CA/server/client identity before enabling it; no hardware is mapped and no credential is bundled." : ""}
    Review licensing, image provenance, lifecycle, backups, resource limits and
    guest readiness before enabling a workload or changing visibility.
  README
  puts "Prepared #{options[:kind]} source in #{output}; nothing was uploaded or published."
rescue ArgumentError, OptionParser::ParseError, Psych::Exception, SystemCallError => error
  warn "ERROR: #{error.message}"
  exit 1
end
