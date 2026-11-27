package desktop

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"net"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type SoftwareCloudMember struct {
	Tier      string          `json:"tier"`
	Effective string          `json:"effective_tier"`
	Status    string          `json:"status"`
	Quota     int64           `json:"quota_bytes_day"`
	Used      int64           `json:"downloaded_bytes_today"`
	Remaining *int64          `json:"remaining_bytes_today"`
	Bound     int             `json:"bound_devices"`
	Max       int             `json:"max_devices"`
	Expires   json.RawMessage `json:"expires_at"`
	Label     string          `json:"label"`
	Failure   string          `json:"failure,omitempty"`
	Attempts  int             `json:"attempts,omitempty"`
}

func (a *App) SettingsSaveCloud(enabled bool, endpoint, token string, clearToken, advanced bool) (CompletionCloudSettings, error) {
	return a.saveCompletionCloud(enabled, endpoint, token, clearToken, &advanced)
}

func (a *App) SettingsRevealCloudKey() string { return a.completionCloudConfig().Token }

func (a *App) SettingsCloudMember() (SoftwareCloudMember, error) {
	config := a.completionCloudConfig()
	var status SoftwareCloudMember
	if config.Token == "" {
		return status, errors.New("请先填写并保存会员 Key")
	}
	client, err := a.newCompletionClient(config)
	if err != nil {
		return status, err
	}
	ctx := a.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	for attempt := 1; attempt <= 3; attempt++ {
		status = SoftwareCloudMember{}
		if err = client.post(ctx, "member/status", struct{}{}, &status); err == nil {
			return status, nil
		}
		if ctx.Err() != nil {
			return SoftwareCloudMember{}, ctx.Err()
		}
		category, retry := classifySoftwareMemberError(err)
		if !retry || attempt == 3 {
			return SoftwareCloudMember{Failure: category, Attempts: attempt}, nil
		}
		timer := time.NewTimer(time.Duration(attempt) * 350 * time.Millisecond)
		select {
		case <-timer.C:
		case <-ctx.Done():
			timer.Stop()
			return SoftwareCloudMember{}, ctx.Err()
		}
	}
	return status, err
}

func classifySoftwareMemberError(err error) (string, bool) {
	var result completionServiceError
	if errors.As(err, &result) {
		switch result.code {
		case "unauthorized":
			return "invalid_key", false
		case "key_revoked", "key_inactive":
			return "inactive_key", false
		case "device_limit_exceeded":
			return "device_limit", false
		case "missing_device_hash":
			return "device_identity", false
		case "service_not_configured":
			return "server", true
		}
		switch {
		case result.status == 401:
			return "invalid_key", false
		case result.status == 403:
			return "access_denied", false
		case result.status == 429:
			return "rate_limited", true
		case result.status >= 500:
			return "server", true
		}
		return "unknown", false
	}
	var dns *net.DNSError
	var certificate *tls.CertificateVerificationError
	var tlsHeader tls.RecordHeaderError
	var network net.Error
	var transport completionTransportError
	switch {
	case errors.As(err, &dns):
		return "dns", true
	case errors.As(err, &certificate) || errors.As(err, &tlsHeader):
		return "tls", true
	case errors.Is(err, context.DeadlineExceeded) || errors.As(err, &network) && network.Timeout():
		return "timeout", true
	case errors.Is(err, windows.WSAECONNREFUSED):
		return "connection_refused", true
	case errors.As(err, &transport):
		return "network", true
	default:
		return "unknown", false
	}
}

func (a *App) SettingsOpenCloudClaim() {
	<-a.ready
	page := "kofi"
	if a.software.startLanguage == "zh-CN" || a.software.startLanguage == "zh-TW" || a.software.startLanguage == "" {
		page = "afdian"
	}
	runtime.BrowserOpenURL(a.ctx, defaultCompletionEndpoint+page+"/claim")
}
