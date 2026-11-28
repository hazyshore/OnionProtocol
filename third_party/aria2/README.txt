V3 packaging stages the pinned aria2 1.37.0 Windows x64 build automatically.
To prepare the files in this directory for a V2 build, run from the repository root:

  .\tools\stage_bundled_aria2.ps1 -Destination .\third_party\aria2

The script verifies the upstream ZIP against a pinned SHA-256 before copying
aria2c.exe and its license files. Pass -Archive to use an existing local ZIP.
