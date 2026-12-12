#!/usr/bin/env ruby
require "cgi"
require "fileutils"
require "optparse"
require "yaml"

root = File.expand_path("..", __dir__)
lab = "labs/freebsd"
canonical = "https://github.com/blackoutsecure/anyvm-balena-poc"
options = { runtime: "anyvm", kind: "app", ref: "main", arch: "amd64", hardware: false }
parser = OptionParser.new do |args|
  args.banner = "Usage: ruby scripts/package-marketplace.rb --repository URL --output .work/PATH [options]"
  args.on("--runtime NAME", %w[freebsd anyvm]) { |value| options[:runtime] = value }
  args.on("--kind NAME", %w[app block]) { |value| options[:kind] = value }
  args.on("--arch NAME", %w[amd64 arm64]) { |value| options[:arch] = value }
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
  if repository.downcase == canonical && (!anyvm || options[:kind] == "block")
    raise ArgumentError, "the canonical repository root is the AnyVM App; use a separate source for this export"
  end
  if anyvm && options[:hardware]
    raise ArgumentError, "the hardware sidecar/guest client is currently a FreeBSD x86-only experiment"
  end
  if !anyvm && options[:arch] != "amd64"
    raise ArgumentError, "the default FreeBSD service supports amd64 guests only; use --runtime anyvm for arm64"
  end
  manifest_path = anyvm ? "balena.yml" : "#{lab}/balena.yml"
  manifest = YAML.safe_load(File.read(File.join(root, manifest_path)))
  if anyvm && options[:arch] == "arm64"
    manifest["name"] += " ARM64"
    manifest.fetch("data")["defaultDeviceType"] = "generic-aarch64"
    manifest.fetch("data")["supportedDeviceTypes"] = ["generic-aarch64"]
  end
  manifest["type"] = options[:kind] == "block" ? "sw.block" : "sw.application"
  if options[:kind] == "block"
    manifest.delete("joinable")
    manifest.delete("post-provisioning")
    manifest.fetch("data").delete("applicationEnvironmentVariables")
  end
  manifest["assets"] = {
    "repository" => { "type" => "blob.asset", "data" => { "url" => repository } },
    "logo" => {
      "type" => "blob.asset",
      "data" => { "url" => "https://raw.githubusercontent.com/#{match[1]}/#{match[2]}/#{options[:ref]}/logo.svg" },
    },
  }
  files = %w[scripts/qmp-command.py scripts/lib/balena.py logo.svg .dockerignore]
  files += if anyvm
            %w[Dockerfile.anyvm.template container/install-anyvm-packages.sh
               container/anyvm.py container/anyvm_catalog.py
               scripts/anyvm-health.py scripts/anyvm-profile.py]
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
    arch = options[:arch] == "arm64" ? "aarch64" : "amd64"
    service.fetch("labels")["io.balena.features.requires.arch.sw"] = arch
    service.fetch("environment")["ANYVM_GUEST_ARCH"] = arch
  end
  File.write(File.join(output, "docker-compose.yml"), YAML.dump(compose))
  File.write(File.join(output, "balena.yml"), YAML.dump(manifest))
  instructions = if options[:kind] == "app"
                   "[![Deploy with balena](https://www.balena.io/deploy.svg)](https://dashboard.balena-cloud.com/deploy?repoUrl=#{CGI.escape(repository)})"
                 else
                   "Create a private balena Block, build this source, and copy its immutable image reference from balenaHub after acceptance."
                 end
  File.write(File.join(output, "README.md"), <<~README)
    # #{manifest.fetch("name")}

    #{manifest.fetch("description")}

    #{instructions}

    Source and operational contract: #{canonical}

    This is a local source export, not a published or supported release.
    Publish these files at the root of #{repository} only after review.
    Deployment and logo URLs require that approved source/ref to be publicly readable.
    An App pulls source from its linked repository; a displayed/pinned Hub release
    does not pin the source fetched for a new deployment.
    #{anyvm ? "The AnyVM service is disabled by default and requires an approved, pre-provisioned #{options[:arch]} qcow2 image, size and SHA-512. No guest is bundled." : "This historical FreeBSD lab requires native x86-64 KVM and is separate from the maintained AnyVM App."}
    #{anyvm ? "For a reviewed image use `python3 scripts/anyvm-profile.py IMAGE --url HTTPS_URL --os OS --release RELEASE --arch #{options[:arch] == "arm64" ? "aarch64" : "x86_64"}`; it prints service variables but does not upload or verify provenance." : ""}
    #{anyvm ? "The shared catalog and `--variables --json`, `--list --json`, `--host` and `--balena-context` references work offline. The adapter uses the pinned public headless JSON interface and directly supervises QEMU. Optional seed disks require a separate read-only mount and SHA-512; no balena credentials or physical devices are automatically passed into guests." : ""}
    #{options[:hardware] ? "The hardware service is included but disabled. Provision a separate mTLS CA/server/client identity before enabling it; no hardware is mapped and no credential is bundled." : ""}
    Review licensing, image provenance, lifecycle, backups, resource limits and
    guest readiness before enabling a workload or changing visibility.
  README
  puts "Prepared #{options[:kind]} source in #{output}; nothing was uploaded or published."
rescue ArgumentError, OptionParser::ParseError, Psych::Exception, SystemCallError => error
  warn "ERROR: #{error.message}"
  exit 1
end
