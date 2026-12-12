#!/usr/bin/env ruby
require "set"
require "uri"
require "yaml"
require "json"
require "open3"

root = File.expand_path("..", __dir__)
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
abort "Default device must be listed exactly once" unless devices.is_a?(Array) &&
  devices.count(data["defaultDeviceType"]) == 1 && devices.uniq == devices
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
disabled = variables.find { |entry| entry.key?("ANYVM_ENABLE_EXPERIMENTAL") }
abort "The App must remain disabled by default" unless disabled && disabled.values.first.to_s == "0"
storage = variables.find { |entry| entry.key?("ANYVM_STATE_MODE") }
abort "The App must default to persistent state" unless storage && storage.values.first == "persistent"
%w[ANYVM_RELEASE ANYVM_BASE_URL ANYVM_BASE_SHA512 ANYVM_BASE_SIZE].each do |name|
  entry = variables.find { |item| item.key?(name) }
  abort "The App must not select an unreviewed image by default" unless entry && entry[name] == ""
end
compose = YAML.safe_load(File.read(File.join(__dir__, "..", "docker-compose.yml")))
service = compose.fetch("services").fetch("anyvm")
abort "The App must retain its named data volume" unless service.fetch("volumes").include?("anyvm-data:/data")
abort "The App needs bounded temporary state" unless service.fetch("tmpfs").include?(
  "/run/anyvm-state:rw,noexec,nosuid,nodev,size=256m,mode=0700")
puts "App manifest and storage settings match the documented defaults"
