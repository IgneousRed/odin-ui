{ pkgs }:
let
  inherit (pkgs) lib stdenv;
  version = "3.10.0";
  # Official v3.10.0 release asset SHA-256 digests, published by GitHub's API:
  # https://api.github.com/repos/juxt/allium-tools/releases/tags/v3.10.0
  artifacts = {
    aarch64-darwin = {
      target = "aarch64-apple-darwin";
      sha256 = "0b7e1f5ab43f2e7b4a9ccf5d3409199c0281651e553aac14ec019bf22f0a1d23";
    };
    aarch64-linux = {
      target = "aarch64-unknown-linux-gnu";
      sha256 = "1674e45c0d7e4f8853ed734e089f7060dd5223bec2562b19f1cdbb8a8a790963";
    };
    x86_64-linux = {
      target = "x86_64-unknown-linux-gnu";
      sha256 = "d5c8d98bd3f49e6889b9cb8e0bfccb1474e20bbbe243f8a6b329f32a6d39f1aa";
    };
  };
  artifact = artifacts.${stdenv.hostPlatform.system}
    or (throw "Allium ${version}: no supported release artifact for ${stdenv.hostPlatform.system}");
  license = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/juxt/allium-tools/v${version}/LICENSE";
    sha256 = "1126322e2cc8d165adc4c792eeb195717de2bcc7b39be1ce77959d78e87ef685";
  };
in pkgs.stdenvNoCC.mkDerivation {
  pname = "allium";
  inherit version;
  src = pkgs.fetchurl {
    url = "https://github.com/juxt/allium-tools/releases/download/v${version}/allium-${artifact.target}.tar.gz";
    inherit (artifact) sha256;
  };
  sourceRoot = ".";
  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;
  nativeBuildInputs = lib.optional stdenv.hostPlatform.isLinux pkgs.autoPatchelfHook;
  buildInputs = lib.optional stdenv.hostPlatform.isLinux stdenv.cc.cc.lib;
  installPhase = ''
    runHook preInstall
    install -Dm755 allium "$out/bin/allium"
    install -Dm644 ${license} "$out/share/licenses/allium/LICENSE"
    runHook postInstall
  '';
  passthru.dependencyUpdate = {
    name = "Allium";
    current = version;
    kind = "github-release";
    repository = "juxt/allium-tools";
  };
  meta = {
    description = "Allium specification language CLI";
    homepage = "https://github.com/juxt/allium-tools";
    license = lib.licenses.mit;
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
    mainProgram = "allium";
    platforms = builtins.attrNames artifacts;
  };
}
