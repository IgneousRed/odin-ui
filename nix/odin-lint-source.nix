{ fetchFromGitHub }:
let
  owner = "IgneousRed";
  repo = "odin-lint";
  version = "0.8.0";
  rev = "7869b3670bb2209c8525852f7941e5f9dd4422cd";
  hash = "sha256-rN/H1m7BWOCQxZiLbr1VFMU1bYA6zHVqDF2b0Mv69Ks=";
in
{
  inherit owner repo version rev hash;
  src = fetchFromGitHub { inherit owner repo rev hash; };
}
