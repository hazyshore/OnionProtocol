package desktop

import (
	"bufio"
	"encoding/xml"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Only expose supported graphics preferences. A missing/invalid field leaves
// the preview's default intact. KK and KKS use different section names.
type ModelGraphics struct {
	LineDepth         *float64 `json:"lineDepth,omitempty"`
	LineWidth         *float64 `json:"lineWidth,omitempty"`
	ForegroundEyes    *bool    `json:"foregroundEyes,omitempty"`
	ForegroundEyebrow *bool    `json:"foregroundEyebrow,omitempty"`
	RampID            *int     `json:"rampId,omitempty"`
	ShaderType        *int     `json:"shaderType,omitempty"`
	SelfShadow        *bool    `json:"selfShadow,omitempty"`
	ShadowDepth       *float64 `json:"shadowDepth,omitempty"`
	Bloom             *bool    `json:"bloom,omitempty"`
	BloomGain         *float64 `json:"bloomGain,omitempty"`
	Grade             *bool    `json:"grade,omitempty"`
	Vignette          *bool    `json:"vignette,omitempty"`
	Occlusion         *bool    `json:"occlusion,omitempty"`
	DepthOfField      *bool    `json:"depthOfField,omitempty"`
}

func readModelGraphics(root, game string) *ModelGraphics {
	file, err := os.OpenInRoot(root, filepath.Join("UserData", "config", "system.xml"))
	if err != nil {
		return nil
	}
	defer file.Close()
	type graphics struct {
		LineDepth                                                string `xml:"lineDepth"`
		LineWidth                                                string `xml:"lineWidth"`
		ForegroundEyes, ForegroundEyebrow                        string
		RampID                                                   string `xml:"rampId"`
		ShaderType                                               string `xml:"shaderType"`
		SelfShadow, Bloom, Vignette, AmplifyOcclus, DepthOfField string
		ShadowDepth                                              string `xml:"shadowDepth"`
	}
	var doc struct{ Etc, Graphic graphics }
	if err = xml.NewDecoder(io.LimitReader(file, 1<<20)).Decode(&doc); err != nil {
		return nil
	}
	settings := doc.Etc
	if game == "kks" {
		settings = doc.Graphic
	}
	flag := func(value string) *bool {
		b, err := strconv.ParseBool(strings.TrimSpace(value))
		if err != nil {
			return nil
		}
		return &b
	}
	out := &ModelGraphics{SelfShadow: flag(settings.SelfShadow), Bloom: flag(settings.Bloom), Vignette: flag(settings.Vignette), Occlusion: flag(settings.AmplifyOcclus), DepthOfField: flag(settings.DepthOfField)}
	if v, err := strconv.ParseUint(strings.TrimSpace(settings.RampID), 10, 31); err == nil {
		id := int(v)
		out.RampID = &id
	}
	if game == "kks" {
		if v, err := strconv.Atoi(strings.TrimSpace(settings.ShaderType)); err == nil && (v == 0 || v == 1) {
			out.ShaderType = &v
		}
	}
	unit := func(value string) *float64 {
		if v, err := strconv.ParseFloat(strings.TrimSpace(value), 64); err == nil && v >= 0 && v <= 1 {
			return &v
		}
		return nil
	}
	out.ShadowDepth = unit(settings.ShadowDepth)
	out.LineDepth = unit(settings.LineDepth)
	out.LineWidth = unit(settings.LineWidth)
	out.ForegroundEyes = flag(settings.ForegroundEyes)
	out.ForegroundEyebrow = flag(settings.ForegroundEyebrow)
	if game == "kk" || game == "kks" {
		out.readColorCorrector(root)
	}
	return out
}

// Only recognize the two switches and the bounded gain in KK/KKS ColorCorrector.
// A saved gain is dormant unless the strength override is enabled.
func (g *ModelGraphics) readColorCorrector(root string) {
	f, err := os.OpenInRoot(root, filepath.Join("BepInEx", "config", "com.bepis.bepinex.colorcorrector.cfg"))
	if err != nil {
		return
	}
	defer f.Close()
	scanner := bufio.NewScanner(io.LimitReader(f, 64<<10))
	var section, override bool
	var gain *float64
	for scanner.Scan() {
		line := strings.TrimSpace(strings.TrimPrefix(scanner.Text(), "\uFEFF"))
		if strings.HasPrefix(line, "[") {
			section = line == "[Post Processing Settings]"
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !section || !ok {
			continue
		}
		v = strings.TrimSpace(v)
		switch strings.TrimSpace(k) {
		case "Enable saturation filter":
			if enabled, e := strconv.ParseBool(v); e == nil {
				g.Grade = &enabled
			}
		case "Enable bloom strength override":
			override, _ = strconv.ParseBool(v)
		case "Bloom strength":
			if n, e := strconv.ParseFloat(v, 64); e == nil && n >= 0 && n <= 2 {
				gain = &n
			}
		}
	}
	if override && scanner.Err() == nil {
		g.BloomGain = gain
	}
}
