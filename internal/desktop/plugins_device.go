package desktop

import (
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
)

type pluginDeviceIdentity struct {
	Schema       int    `json:"schema"`
	Installation string `json:"installation_id"`
	Device       string `json:"device_id"`
	Hash         string `json:"device_hash"`
	Auth         string `json:"auth_mode"`
	Public       string `json:"public_key_pem"`
	Protected    string `json:"private_key"`
	key          ed25519.PrivateKey
}

func pluginDPAPI(raw []byte, protect bool) ([]byte, error) {
	if len(raw) == 0 || len(raw) > 64<<10 {
		return nil, errors.New("设备签名配置无效")
	}
	out, err := windowsUserData(raw, protect, "OnionProtocol Plugin Cloud Identity")
	if err != nil {
		return nil, errors.New("无法访问 Windows 保护的插件云端身份")
	}
	return out, nil
}

func pluginReadIdentity(file string) (*pluginDeviceIdentity, error) {
	var id pluginDeviceIdentity
	if err := readJSON(file, &id); err != nil {
		return nil, err
	}
	raw, err := base64.StdEncoding.DecodeString(id.Protected)
	if err != nil {
		return nil, errors.New("插件云端身份无效")
	}
	plain, err := pluginDPAPI(raw, false)
	if err != nil {
		return nil, err
	}
	defer clear(plain)
	block, _ := pem.Decode(plain)
	if block == nil {
		return nil, errors.New("插件云端身份无效")
	}
	key, err := x509.ParsePKCS8PrivateKey(block.Bytes)
	if err != nil {
		return nil, errors.New("插件云端身份无效")
	}
	var ok bool
	id.key, ok = key.(ed25519.PrivateKey)
	if !ok || !pluginIdentifier.MatchString(id.Installation) {
		return nil, errors.New("插件云端身份无效")
	}
	return &id, nil
}

func newPluginIdentity(device, hash string) (*pluginDeviceIdentity, error) {
	pub, key, err := ed25519.GenerateKey(nil)
	if err != nil {
		return nil, err
	}
	public, err := x509.MarshalPKIXPublicKey(pub)
	if err != nil {
		return nil, err
	}
	private, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		return nil, err
	}
	defer clear(private)
	plain := pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: private})
	defer clear(plain)
	encrypted, err := pluginDPAPI(plain, true)
	if err != nil {
		return nil, err
	}
	return &pluginDeviceIdentity{Schema: 1, Installation: strings.ReplaceAll(uuid.NewString(), "-", ""), Device: device, Hash: hash, Auth: "guest",
		Public: string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: public})), Protected: base64.StdEncoding.EncodeToString(encrypted), key: key}, nil
}

func (a *App) pluginDevice(ctx context.Context, cfg pluginCloudConfig) (*pluginDeviceIdentity, error) {
	dir := a.pluginCloudLegacyDir(cfg)
	file := filepath.Join(dir, "device_identity.json")
	id, err := pluginReadIdentity(file)
	if errors.Is(err, os.ErrNotExist) {
		hash := a.completionDevice()
		if hash == "" {
			return nil, errors.New("无法生成插件云端设备标识")
		}
		id, err = newPluginIdentity(cfg.DeviceID, hash)
		if err == nil {
			err = savePluginIdentity(file, id)
		}
	}
	if err != nil {
		return nil, err
	}
	if id.Device == "" && cfg.DeviceID != "" {
		id.Device = cfg.DeviceID
	}
	if id.Device == "" {
		var registered struct {
			Device string `json:"device_id"`
		}
		payload := map[string]string{"installation_id": id.Installation, "device_hash": id.Hash, "public_key": id.Public, "app_version": pluginClientVersion, "auth_mode": "guest"}
		if err := a.pluginAPIRequest(ctx, cfg, "POST", "devices/register", payload, &registered, id, true); err != nil {
			return nil, err
		}
		if !pluginIdentifier.MatchString(registered.Device) {
			return nil, errors.New("插件云端设备注册响应无效")
		}
		id.Device = registered.Device
		if err := savePluginIdentity(file, id); err != nil {
			return nil, err
		}
	}
	return id, nil
}

func savePluginIdentity(file string, id *pluginDeviceIdentity) error {
	tmp, err := stageJSON(file, id)
	if err != nil {
		return err
	}
	defer os.Remove(tmp)
	return os.Rename(tmp, file)
}

func (id *pluginDeviceIdentity) sign(headers map[string]string, method, route string, body []byte, registration bool) {
	device := id.Device
	if registration {
		device = id.Installation
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(body))
	timestamp := strconv.FormatInt(time.Now().Unix(), 10)
	nonce := shareID()
	canon := strings.Join([]string{strings.ToUpper(method), "/v1/" + strings.TrimLeft(route, "/"), digest, timestamp, nonce, device}, "\n")
	headers["X-Onion-Device"], headers["X-Onion-Timestamp"], headers["X-Onion-Nonce"] = device, timestamp, nonce
	headers["X-Onion-Content-SHA256"] = digest
	headers["X-Onion-Signature"] = base64.StdEncoding.EncodeToString(ed25519.Sign(id.key, []byte(canon)))
}
