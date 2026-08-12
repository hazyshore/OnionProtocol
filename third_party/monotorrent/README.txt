MonoTorrent host runtime for OnionProtocol Mod Upgrade.

Build from the pinned source project:
  powershell -ExecutionPolicy Bypass -File tools\build_monotorrent_host.ps1

The resulting OnionProtocol.MonoTorrentHost.exe uses MonoTorrent 3.0.0 and is
the P2P backend. It follows KKManager's relevant swarm settings: no DHT, no
local peer discovery, peer exchange enabled, initial seeding enabled.

Upstream package and source:
  https://www.nuget.org/packages/MonoTorrent/3.0.0
  https://github.com/alanmcgovern/monotorrent

The updater keeps a successful host process alive for seeding until the
application exits or the transfer is cancelled. The default listen port is
0 (an OS-assigned port); set a fixed port and enable port forwarding only when
the user has configured the corresponding firewall/router rule.

Do not replace it with aria2c. aria2 remains the HTTP/FTP direct-transfer
backend only.
