package desktop

import (
	"bytes"
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unsafe"

	"golang.org/x/crypto/scrypt"
	"golang.org/x/sys/windows"
)

const onionFooterMagic = "ONIONPKG1"
const onionFormat = "OnionProtocol.Package"
const onionPlainMagic = "OPM1"
const onionTagSize = 16

var onionPackageID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,80}$`)
var onionDefaultKDF = onionKDF{N: 1 << 14, R: 8, P: 1, Length: 32}
var errOnionAuthentication = errors.New("Onion 包校验失败，请检查密码、图片密钥或文件完整性")

type onionKDF struct {
	N      int `json:"n"`
	R      int `json:"r"`
	P      int `json:"p"`
	Length int `json:"dklen"`
}
type onionFooter struct {
	Format      string   `json:"format"`
	Version     int      `json:"version"`
	Algorithm   string   `json:"algorithm"`
	Mode        string   `json:"kdf"`
	Params      onionKDF `json:"kdf_params"`
	Salt        string   `json:"salt"`
	Nonce       string   `json:"nonce"`
	Package     string   `json:"package_id"`
	Part        int      `json:"part_index"`
	Count       int      `json:"part_count"`
	Offset      int64    `json:"payload_offset"`
	Length      int64    `json:"ciphertext_size"`
	Fingerprint string   `json:"key_fingerprint,omitempty"`
	Tag         string   `json:"tag"`
}
type onionManifest struct {
	Name        string `json:"payload_name"`
	Size        int64  `json:"payload_size"`
	SHA         string `json:"payload_sha256"`
	Compression string `json:"compression"`
	Created     int64  `json:"created_at"`
}

func (f onionFooter) aad() []byte {
	values := map[string]any{
		"format": f.Format, "version": f.Version, "algorithm": f.Algorithm, "kdf": f.Mode,
		"kdf_params": map[string]int{"n": f.Params.N, "r": f.Params.R, "p": f.Params.P, "dklen": f.Params.Length},
		"salt":       f.Salt, "nonce": f.Nonce, "package_id": f.Package, "part_index": f.Part,
		"part_count": f.Count, "payload_offset": f.Offset, "ciphertext_size": f.Length,
	}
	if f.Fingerprint != "" {
		values["key_fingerprint"] = f.Fingerprint
	}
	result, _ := json.Marshal(values)
	return result
}

func readArchiveOnion(path string) (onionFooter, bool, error) {
	var f onionFooter
	input, err := os.Open(path)
	if err != nil {
		return f, false, err
	}
	defer input.Close()
	st, err := input.Stat()
	if err != nil || st.Size() < 4+int64(len(onionFooterMagic)) {
		return f, false, err
	}
	var trailer [4 + len(onionFooterMagic)]byte
	end := st.Size() - int64(len(trailer))
	if _, err := input.ReadAt(trailer[:], end); err != nil {
		return f, false, err
	}
	if string(trailer[4:]) != onionFooterMagic {
		return f, false, nil
	}
	meta := int64(binary.LittleEndian.Uint32(trailer[:4]))
	if meta < 1 || meta > 256<<10 || meta > end {
		return f, true, errors.New("Onion 包尾部长度无效")
	}
	raw := make([]byte, meta)
	if _, err := input.ReadAt(raw, end-meta); err != nil {
		return f, true, err
	}
	if err := json.Unmarshal(raw, &f); err != nil || f.Format != onionFormat || f.Version != 1 || f.Algorithm != "AES-256-GCM" ||
		!onionPackageID.MatchString(f.Package) || f.Part < 1 || f.Count < f.Part || f.Count > 10000 ||
		f.Offset < 0 || f.Offset > end-meta || f.Length <= 8 || f.Length != end-meta-f.Offset {
		return f, true, errors.New("Onion 包元数据无效")
	}
	return f, true, nil
}

func archiveDigest(ctx context.Context, path string) (int64, string, error) {
	input, err := shareSingleFile(path)
	if err != nil {
		return 0, "", err
	}
	file, err := input.open()
	if err != nil {
		return 0, "", err
	}
	defer file.Close()
	hash := sha256.New()
	size, err := io.Copy(hash, shareReader{ctx, file})
	if err == nil && size != input.info.Size() {
		err = errors.New("文件在读取时发生变化")
	}
	return size, hex.EncodeToString(hash.Sum(nil)), err
}

func onionImageKey(ctx context.Context, path string) ([]byte, string, error) {
	if path == "" {
		return nil, "", errors.New("请选择原始图片密钥")
	}
	input, err := shareSingleFile(path)
	if err != nil {
		return nil, "", err
	}
	file, err := input.open()
	if err != nil {
		return nil, "", err
	}
	defer file.Close()
	material, digest := sha256.New(), sha256.New()
	material.Write([]byte("OnionProtocol image key material v1\x00"))
	if _, err := io.Copy(io.MultiWriter(material, digest), shareReader{ctx, file}); err != nil {
		return nil, "", err
	}
	return material.Sum(nil), hex.EncodeToString(digest.Sum(nil))[:16], nil
}

func onionCipher(ctx context.Context, f onionFooter, pass, image string) (cipher.AEAD, []byte, string, error) {
	p := f.Params
	if p.N < 2 || p.N > 1<<20 || p.N&(p.N-1) != 0 || p.R < 1 || p.R > 32 ||
		p.P < 1 || p.P > 4 || 128*p.N*p.R > 128<<20 || p.Length != 32 {
		return nil, nil, "", errors.New("Onion 密钥派生参数无效")
	}
	salt, saltErr := base64.RawURLEncoding.DecodeString(f.Salt)
	nonce, nonceErr := base64.RawURLEncoding.DecodeString(f.Nonce)
	if saltErr != nil || nonceErr != nil || len(salt) != 16 || len(nonce) != 12 {
		return nil, nil, "", errors.New("Onion 包密钥参数无效")
	}
	var secret []byte
	var fingerprint string
	switch f.Mode {
	case "builtin":
		secret = []byte("OnionProtocol builtin package key v1; format privacy only")
	case "password":
		if pass == "" {
			return nil, nil, "", errors.New("该 Onion 包需要密码")
		}
		secret = []byte(pass)
	case "image", "image+password":
		var err error
		secret, fingerprint, err = onionImageKey(ctx, image)
		if err != nil {
			return nil, nil, "", err
		}
		if f.Fingerprint != "" && !strings.EqualFold(f.Fingerprint, fingerprint) {
			clear(secret)
			return nil, nil, "", errors.New("图片密钥与 Onion 包不匹配")
		}
		if f.Mode == "image+password" {
			if pass == "" {
				clear(secret)
				return nil, nil, "", errors.New("该 Onion 包还需要密码")
			}
			combined := sha256.New()
			combined.Write([]byte("OnionProtocol image+password key material v1\x00"))
			combined.Write(secret)
			combined.Write([]byte{0})
			combined.Write([]byte(pass))
			clear(secret)
			secret = combined.Sum(nil)
		}
	default:
		return nil, nil, "", errors.New("Onion 密钥方式无效")
	}
	defer clear(secret)
	key, err := scrypt.Key(secret, salt, p.N, p.R, p.P, p.Length)
	if err != nil {
		return nil, nil, "", err
	}
	defer clear(key)
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, nil, "", err
	}
	gcm, err := cipher.NewGCM(block)
	return gcm, nonce, fingerprint, err
}

// Use the standard library AEAD in place on file-backed scratch storage.
// Unlike a heap buffer this does not require keeping an entire volume in RAM.
func mapOnionScratch(dir string, size int64) ([]byte, func(), error) {
	if size <= 0 || size > (1<<36)-16 {
		return nil, nil, errors.New("Onion 分卷超过加密上限")
	}
	file, err := os.CreateTemp(dir, ".onion-work-*")
	if err != nil {
		return nil, nil, err
	}
	closeFile := func() { _ = file.Close(); _ = os.Remove(file.Name()) }
	if err := file.Truncate(size); err != nil {
		closeFile()
		return nil, nil, err
	}
	handle, err := windows.CreateFileMapping(windows.Handle(file.Fd()), nil, windows.PAGE_READWRITE, 0, 0, nil)
	if err != nil {
		closeFile()
		return nil, nil, err
	}
	address, err := windows.MapViewOfFile(handle, windows.FILE_MAP_WRITE, 0, 0, uintptr(size))
	_ = windows.CloseHandle(handle)
	if err != nil {
		closeFile()
		return nil, nil, err
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(address)), int(size)), func() {
		_ = windows.UnmapViewOfFile(address)
		closeFile()
	}, nil
}

func onionRandom(size int) (string, error) {
	raw := make([]byte, size)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(raw), nil
}

func sealArchiveOnion(ctx context.Context, source, media, target, scratch string, f onionFooter, pass, image string) error {
	payload, err := shareSingleFile(source)
	if err != nil {
		return err
	}
	cover, err := shareSingleFile(media)
	if err != nil {
		return err
	}
	f.Format, f.Version, f.Algorithm = onionFormat, 1, "AES-256-GCM"
	f.Params, f.Offset = onionDefaultKDF, cover.info.Size()
	if f.Salt, err = onionRandom(16); err != nil {
		return err
	}
	if f.Nonce, err = onionRandom(12); err != nil {
		return err
	}
	size, hash, err := archiveDigest(ctx, source)
	if err != nil {
		return err
	}
	manifest, err := json.Marshal(onionManifest{payload.rel, size, hash, "7z", time.Now().Unix()})
	if err != nil {
		return err
	}
	header := binary.LittleEndian.AppendUint32([]byte(onionPlainMagic), uint32(len(manifest)))
	header = append(header, manifest...)
	f.Length = int64(len(header)) + size
	gcm, nonce, fingerprint, err := onionCipher(ctx, f, pass, image)
	if err != nil {
		return err
	}
	f.Fingerprint = fingerprint
	buffer, release, err := mapOnionScratch(scratch, f.Length+onionTagSize)
	if err != nil {
		return err
	}
	defer release()
	copy(buffer, header)
	file, err := payload.open()
	if err != nil {
		return err
	}
	_, err = io.ReadFull(shareReader{ctx, file}, buffer[len(header):f.Length])
	_ = file.Close()
	if err != nil {
		return err
	}
	if digest := sha256.Sum256(buffer[len(header):f.Length]); hex.EncodeToString(digest[:]) != hash {
		return errors.New("压缩分卷在打包时发生变化")
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	gcm.Seal(buffer[:0], nonce, buffer[:f.Length], f.aad())
	f.Tag = base64.RawURLEncoding.EncodeToString(buffer[f.Length:])
	footer, err := json.Marshal(f)
	if err != nil {
		return err
	}
	return shareWriteNew(target, func(out *os.File) error {
		file, err := cover.open()
		if err != nil {
			return err
		}
		defer file.Close()
		if n, err := io.Copy(out, shareReader{ctx, file}); err != nil || n != f.Offset {
			return errors.Join(err, errors.New("素材文件在打包时发生变化"))
		}
		if _, err := io.Copy(out, shareReader{ctx, bytes.NewReader(buffer[:f.Length])}); err != nil {
			return err
		}
		trailer := binary.LittleEndian.AppendUint32(footer, uint32(len(footer)))
		_, err = out.Write(append(trailer, onionFooterMagic...))
		return errors.Join(err, ctx.Err())
	})
}

func openArchiveOnion(ctx context.Context, source, target, scratch string, f onionFooter, pass, image string) (string, error) {
	tag, err := base64.RawURLEncoding.DecodeString(f.Tag)
	if err != nil || len(tag) != onionTagSize {
		return "", errors.New("Onion 包校验标签无效")
	}
	gcm, nonce, _, err := onionCipher(ctx, f, pass, image)
	if err != nil {
		return "", err
	}
	buffer, release, err := mapOnionScratch(scratch, f.Length+onionTagSize)
	if err != nil {
		return "", err
	}
	defer release()
	file, err := os.Open(source)
	if err != nil {
		return "", err
	}
	_, err = io.ReadFull(shareReader{ctx, io.NewSectionReader(file, f.Offset, f.Length)}, buffer[:f.Length])
	_ = file.Close()
	if err != nil {
		return "", err
	}
	copy(buffer[f.Length:], tag)
	plain, err := gcm.Open(buffer[:0], nonce, buffer, f.aad())
	if err != nil {
		return "", errOnionAuthentication
	}
	if len(plain) < 8 || string(plain[:4]) != onionPlainMagic {
		return "", errors.New("Onion 包清单无效")
	}
	header := int(binary.LittleEndian.Uint32(plain[4:8])) + 8
	if header <= 8 || header > 1<<20+8 || header > len(plain) {
		return "", errors.New("Onion 包清单长度无效")
	}
	var manifest onionManifest
	if err := json.Unmarshal(plain[8:header], &manifest); err != nil {
		return "", errors.New("Onion 包清单无效")
	}
	name, err := upgradeRelative(manifest.Name, false)
	if err != nil || name != manifest.Name || strings.Contains(name, "/") {
		return "", errors.New("Onion 包内文件名无效")
	}
	body := plain[header:]
	hash := sha256.Sum256(body)
	if int64(len(body)) != manifest.Size || !strings.EqualFold(hex.EncodeToString(hash[:]), manifest.SHA) {
		return "", fmt.Errorf("Onion 分卷 %d 的内容校验失败", f.Part)
	}
	path := filepath.Join(target, name)
	err = shareWriteNew(path, func(out *os.File) error {
		_, err := io.Copy(out, shareReader{ctx, bytes.NewReader(body)})
		return errors.Join(err, ctx.Err())
	})
	return path, err
}
