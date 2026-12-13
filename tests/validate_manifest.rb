#!/usr/bin/env ruby
require "set"
require "uri"
require "yaml"
require "json"
require "open3"
require_relative "../scripts/marketplace-manifests"

root = File.expand_path("..", __dir__)
MarketplaceManifests.sync(root, check: true)
manifest = YAML.safe_load(File.read(File.join(root, "balena.yml")))
abort "App manifest must be a mapping" unless manifest.is_a?(Hash)
abort "App type must be sw.application" unless manifest["type"] == "sw.application"
%w[name description post-provisioning].each do |field|
  abort "App #{field} is required" unless manifest[field].is_a?(String) && !manifest[field].strip.empty?
end
abort "App version must be semver" unless manifest["version"].is_a?(String) &&
  manifest["version"].match?(/\A(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:[-+][0-9A-Za-z.-]+)?\z/)
image_versions = File.read(File.join(root, "Dockerfile.anyvm.template"))
  .scan(/\borg\.opencontainers\.image\.version="([^"]+)"/).flatten
abort "Image version label must match the App version" unless image_versions == [manifest["version"]]

assets = manifest.fetch("assets")
%w[repository logo].each do |name|
  asset = assets.fetch(name)
  url = URI.parse(asset.fetch("data").fetch("url"))
  abort "#{name} must be an HTTPS blob asset" unless asset["type"] == "blob.asset" && url.is_a?(URI::HTTPS)
end
abort "App repository URL is incorrect" unless assets["repository"]["data"]["url"] ==
  "https://github.com/blackoutsecure/anyvm-balena-poc"

data = manifest.fetch("data")
devices = data.fetch("supportedDeviceTypes")
inventory = JSON.parse(File.read(File.join(__dir__, "balena-device-types.json")))
device_arch = {}
inventory.each do |arch, slugs|
  slugs.each do |slug|
    abort "Duplicate device type in the balena inventory: #{slug}" if device_arch.key?(slug)
    device_arch[slug] = arch
  end
end
compatible_arches = %w[amd64 aarch64]
compatible = device_arch.select { |_, arch| compatible_arches.include?(arch) }.keys
abort "The App must list every active 64-bit device type exactly once" unless
  devices.is_a?(Array) && devices.sort == compatible.sort
abort "The App must default to Generic ARM64" unless data["defaultDeviceType"] == "generic-aarch64"
readme = File.read(File.join(root, "README.md"))
hardware_section = readme.split("### Host architectures and selectable devices\n", 2).fetch(1)
  .split("\n## Configuration", 2).fetch(0)
documented_devices = hardware_section.scan(/^\| [^|\n]+ \| `([^`]+)` \| `([^`]+)` \| (✅|❌)(?:\[\^[\w-]+\])? \|$/)
expected_devices = device_arch.map { |slug, arch| [slug, arch, compatible_arches.include?(arch) ? "✅" : "❌"] }
abort "README hardware table must classify every active balena device type" unless
  documented_devices.sort == expected_devices.sort
variables = data.fetch("applicationEnvironmentVariables")
abort "Environment defaults must be a list" unless variables.is_a?(Array)
names = Set.new
reference, errors, status = Open3.capture3(
  "python3", File.join(root, "scripts/anyvm-profile.py"), "--variables", "--json")
abort "Cannot read shared variable catalog: #{errors}" unless status.success?
accepted = JSON.parse(reference)
variables.each do |entry|
  abort "Each environment default must be a single mapping" unless entry.is_a?(Hash) && entry.size == 1
  name, value = entry.first
  abort "Invalid or duplicate environment name" unless name.is_a?(String) &&
    name.match?(/\AANYVM_[A-Z0-9_]+\z/) && names.add?(name)
  abort "Environment values must be scalar" unless [String, Integer, Float, TrueClass, FalseClass].any? { |type| value.is_a?(type) }
  abort "Unknown adapter variable #{name}" unless accepted.key?(name)
end
defaults = variables.reduce({}, :merge)
abort "The App must remain disabled by default" unless defaults["ANYVM_ENABLE_EXPERIMENTAL"].to_s == "0"
abort "The App must expose the default OS selector" unless
  defaults["ANYVM_OS"] == accepted.fetch("ANYVM_OS").fetch("default")
abort "The App must default to persistent state" unless
  defaults.fetch("ANYVM_STATE_MODE", accepted.fetch("ANYVM_STATE_MODE").fetch("default")) == "persistent"
abort "The App must select the guest architecture automatically" if defaults.key?("ANYVM_GUEST_ARCH")
%w[ANYVM_RELEASE ANYVM_BASE_URL ANYVM_BASE_SHA512 ANYVM_BASE_SIZE].each do |name|
  abort "Stock selection must leave release and custom-image fields unset" unless defaults.fetch(name, "") == ""
end
compose = YAML.safe_load(File.read(File.join(__dir__, "..", "docker-compose.yml")))
service = compose.fetch("services").fetch("anyvm")
abort "The App must retain its named data volume" unless service.fetch("volumes").include?("anyvm-data:/data")
abort "The App needs bounded temporary state" unless service.fetch("tmpfs").include?(
  "/run/anyvm-state:rw,noexec,nosuid,nodev,size=256m,mode=0700")
downstream = YAML.safe_load(File.read(File.join(root, "examples/downstream-app.compose.yml")))
downstream_service = downstream.fetch("services").fetch("anyvm")
abort "Downstream example must reference the adapter submodule" unless downstream_service["build"] == {
  "context" => "./anyvm-adapter", "dockerfile" => "Dockerfile.anyvm.template"
}
abort "Downstream service must retain the canonical runtime contract" unless
  downstream_service.reject { |key, _| key == "build" } == service.reject { |key, _| key == "build" }
%w[networks volumes].each do |key|
  abort "Downstream example must retain canonical #{key}" unless downstream[key] == compose[key]
end
puts "App manifest and storage settings match the documented defaults"
