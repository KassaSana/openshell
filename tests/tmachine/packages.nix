# SPDX-License-Identifier: Apache-2.0

# Package-manager layers: pinned packages installed by the distro's own
# package manager (dpkg or rpm), with their maintainer scripts, so the
# package database lists them. One is built in a VM inside the Nix build
# (run-in-vm.nix), against the distro base plus its boot layers
# (`layers.boot.<distro>`), and must sit directly on them: an
# environment has at most one, right after its boot layers, because package
# databases don't stack across layers.
#
# In the VM, a oneshot unit (scripts/package-layer.sh) mounts an overlay whose
# lower directory is the booted root, chroots into it and installs the
# packages offline. Services don't start (policy-rc.d on Ubuntu; rpm
# scriptlets don't start them). The overlay's upper directory, the files the
# install wrote, is the layer. Deletions (overlay whiteouts) fail the build:
# the assembler can't express them.
#
# Below are the Docker and Fedora environments' layers with their pinned
# packages: each list is the packages plus the dependencies the stock distro
# base lacks.
{
  pkgs,
  pick,
  images,
  layers,
  assemble,
  qemu,
}:

let
  runInVm = import ./run-in-vm.nix { inherit pkgs qemu; };

  mkPackageLayer =
    {
      name,
      distro,
      packages,
    }:
    let
      builder = layers.mkLayer {
        # .github/actions/setup-nix/action.yml excludes tmachine-layer-package-builder- from Cachix.
        name = "package-builder-${name}";
        dirs = [ { path = "var/tmp/tmachine-packages"; } ];
        files = [
          {
            path = "usr/local/libexec/tmachine-package-layer.sh";
            src = "${./scripts/package-layer.sh}";
            mode = "0755";
          }
          {
            path = "usr/local/libexec/tmachine-check-no-deletions.py";
            src = "${./scripts/check-no-deletions.py}";
          }
        ]
        ++ map (p: {
          path = "var/tmp/tmachine-packages/${baseNameOf (toString p)}";
          src = "${p}";
        }) packages;
        symlinks = [
          # The second disk is the output, not an inputs disk.
          {
            path = "etc/systemd/system/tmachine-inputs.service";
            target = "/dev/null";
          }
        ];
        units = [
          (layers.unit {
            name = "tmachine-package-layer.service";
            wantedBy = [ "multi-user.target" ];
            text = ''
              [Unit]
              Description=Install the packages of a tmachine package-manager layer
              After=local-fs.target

              [Service]
              Type=oneshot
              ExecStart=/usr/local/libexec/tmachine-package-layer.sh
              StandardOutput=journal+console
              StandardError=journal+console
            '';
          })
        ];
      };
      disk = assemble.mkBootFiles {
        # .github/actions/setup-nix/action.yml excludes this prefix from Cachix.
        name = "tmachine-package-builder-${name}";
        image = images.${distro};
        layers = [
          layers.boot.${distro}
          builder
        ];
      };
    in
    runInVm {
      name = "tmachine-layer-packages-${name}.tar.zst";
      disk = "${disk}/rootfs.qcow2";
      outLabel = "PACKAGE_LAYER";
      failure = "installing the packages of ${name} failed; see the console output above";
      kernelBoot = disk;
      extraDevices = [
        "-nic"
        "none"
      ];
      timeout = 1200;
      collect = ''
        debugfs -R "dump /layer.tar layer.tar" out.ext4
        zstd -q -T0 -3 layer.tar -o "$out"
      '';
    };

  pins = pick (builtins.fromJSON (builtins.readFile ./packages.lock.json));
  fetch = pin: pkgs.fetchurl (pin // { name = baseNameOf (pin.url or (builtins.head pin.urls)); });

in
{
  inherit mkPackageLayer;
  # Ubuntu with Docker's pinned packages.
  ubuntuDocker = mkPackageLayer {
    name = "ubuntu-docker";
    distro = "ubuntu";
    packages = map fetch pins.ubuntu;
  };
  # Fedora with git (the tests run it).
  fedora = mkPackageLayer {
    name = "fedora";
    distro = "fedora";
    packages = map fetch pins.fedora;
  };
}
