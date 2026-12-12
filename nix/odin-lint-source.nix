{ fetchFromGitHub }:
let
  owner = "IgneousRed";
  repo = "odin-lint";
  version = "0.8.2";
  rev = "3e386604f6f1f2d24fd6b5122ada7e5a31cbb6bb";
  hash = "sha256-wlT4000VnNDOei9WTRddUHRSt79U/DYiwIyp90A+G7M=";
in
{
  inherit owner repo version rev hash;
  src = fetchFromGitHub { inherit owner repo rev hash; };
}
