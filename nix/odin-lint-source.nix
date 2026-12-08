{ fetchFromGitHub }:
let
  owner = "IgneousRed";
  repo = "odin-lint";
  version = "0.8.1";
  rev = "7f25135cc9c686f70200f26e63a104dd25ff836b";
  hash = "sha256-F0/TzoAs+YirA46Bi+cIZmALgdEHfdP3j1QQlO0S7M0=";
in
{
  inherit owner repo version rev hash;
  src = fetchFromGitHub { inherit owner repo rev hash; };
}
