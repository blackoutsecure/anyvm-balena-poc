#!/usr/bin/env ruby
require "yaml"

module MarketplaceManifests
  def self.for_kind(app, kind)
    raise ArgumentError, "kind must be app or block" unless %w[app block].include?(kind)
    manifest = Marshal.load(Marshal.dump(app))
    if kind == "block"
      manifest["name"] = "AnyVM Runtime Block - Community Preview"
      manifest["description"] = "Add AnyVM to an existing balena App on ARM64 or x64. " \
        "Set ANYVM_OS to select a verified guest image. The consuming App must supply " \
        "/dev/kvm, a persistent /data volume and the runtime's Compose settings."
      manifest["type"] = "sw.block"
      manifest.delete("joinable")
      manifest.delete("post-provisioning")
      manifest.fetch("data").delete("applicationEnvironmentVariables")
    end
    manifest
  end

  def self.sync(root, check:)
    app = YAML.safe_load(File.read(File.join(root, "balena.yml")))
    %w[app block].each do |kind|
      path = File.join(root, "balena-#{kind}.yml")
      expected = for_kind(app, kind)
      if check
        unless File.file?(path) && YAML.safe_load(File.read(path)) == expected
          raise ArgumentError, "balena-#{kind}.yml is stale; run ruby scripts/marketplace-manifests.rb --write"
        end
      else
        File.write(path, "# Generated from balena.yml by scripts/marketplace-manifests.rb; do not edit.\n" +
          YAML.dump(expected))
      end
    end
  end
end

if $PROGRAM_NAME == __FILE__
  begin
    raise ArgumentError, "Usage: ruby scripts/marketplace-manifests.rb --check|--write" unless
      ARGV.size == 1 && %w[--check --write].include?(ARGV.first)
    MarketplaceManifests.sync(File.expand_path("..", __dir__), check: ARGV.first == "--check")
  rescue ArgumentError, Psych::Exception, SystemCallError => error
    warn "ERROR: #{error.message}"
    exit 1
  end
end
