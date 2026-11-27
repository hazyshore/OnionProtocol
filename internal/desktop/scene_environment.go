package desktop

import (
	"context"
	"fmt"
	"io"
)

type sceneObjectStream struct {
	ParseError   string           `json:"parse_error"`
	End          int64            `json:"object_stream_end"`
	Complete     bool             `json:"object_stream_complete"`
	MapID        int32            `json:"map_id"`
	MapOption    *bool            `json:"map_option"`
	SunLightType int32            `json:"sun_light_type"`
	ACENo        int32            `json:"ace_no"`
	ACEBlend     float64          `json:"ace_blend"`
	Bloom        *bool            `json:"enable_bloom"`
	Depth        *bool            `json:"enable_depth"`
	Vignette     *bool            `json:"enable_vignette"`
	Fog          *bool            `json:"enable_fog"`
	Shadow       *bool            `json:"enable_shadow"`
	Background   string           `json:"background"`
	Frame        string           `json:"frame"`
	Tail         string           `json:"tail"`
	ModHeader    string           `json:"mod_header"`
	MapTransform map[string]any   `json:"map_transform"`
	Settings     map[string]any   `json:"settings"`
	Cameras      []map[string]any `json:"cameras"`
	Lights       map[string]any   `json:"lights"`
	Audio        map[string]any   `json:"audio"`
	PluginData   map[string]any   `json:"plugin_data"`
}

func emptySceneEnvironment() sceneObjectStream {
	return sceneObjectStream{MapID: -1, SunLightType: -1, ACENo: -1,
		MapTransform: map[string]any{}, Settings: map[string]any{}, Cameras: []map[string]any{},
		Lights: map[string]any{}, Audio: map[string]any{}, PluginData: map[string]any{}}
}

func readSceneEnvironment(ctx context.Context, payload *io.SectionReader, version string, end int64) (env sceneObjectStream) {
	env = emptySceneEnvironment()
	env.End, env.Complete = end, true
	r := sceneDecoder{newShareSceneCursor(ctx, payload), shareSceneVersionCode(version)}
	r.jump(end)
	var reason string
	defer func() {
		if reason != "" {
			env.ParseError = fmt.Sprintf("%s (pos=%d)", reason, r.pos)
		}
	}()
	defer sceneDecodeFailure(&reason)

	env.MapID = r.integer()
	env.MapTransform = r.transform()
	env.SunLightType = r.integer()
	option := r.flag("mapOption")
	env.MapOption = &option
	env.ACENo = r.integer()
	settings := env.Settings
	settings["map"], settings["caMap"], settings["sunLightType"] = env.MapID, env.MapTransform, env.SunLightType
	settings["mapOption"], settings["aceNo"] = option, env.ACENo
	if r.code >= 200 {
		env.ACEBlend = r.number("aceBlend")
		settings["aceBlend"] = env.ACEBlend
		settings["enableAOE"] = r.flag("enableAOE")
		settings["aoeColor"] = r.shortColor()
		settings["aoeRadius"] = r.number("aoe radius")
	} else if r.code <= 100 {
		settings["deprecated_v001_bool"] = r.flag("deprecated bool")
		settings["deprecated_v001_float"] = r.number("deprecated float")
		settings["deprecated_v001_string"] = r.shortText("deprecated string")
	}
	readFlag := func(key string) *bool {
		value := r.flag(key)
		settings[key] = value
		return &value
	}
	env.Bloom = readFlag("enableBloom")
	settings["bloomIntensity"] = r.number("bloom intensity")
	settings["bloomBlur"] = r.number("bloom blur")
	if r.code >= 200 {
		settings["bloomThreshold"] = r.number("bloom threshold")
	} else if r.code <= 100 {
		settings["deprecated_v001_bool2"] = r.flag("deprecated bool2")
	}
	env.Depth = readFlag("enableDepth")
	settings["depthFocalSize"] = r.number("depth focal")
	settings["depthAperture"] = r.number("depth aperture")
	env.Vignette = readFlag("enableVignette")
	if r.code <= 100 {
		settings["deprecated_v001_float2"] = r.number("deprecated float2")
	}
	env.Fog = readFlag("enableFog")
	if r.code >= 200 {
		settings["fogColor"] = r.shortColor()
		settings["fogHeight"] = r.number("fog height")
		settings["fogStartDistance"] = r.number("fog start")
	}
	settings["enableSunShafts"] = r.flag("enableSunShafts")
	if r.code >= 200 {
		settings["sunThresholdColor"] = r.shortColor()
		settings["sunColor"] = r.shortColor()
	}
	if r.code >= 400 {
		settings["sunCaster"] = r.integer()
	}
	if r.code >= 200 {
		env.Shadow = readFlag("enableShadow")
	}
	if r.code >= 400 {
		settings["faceNormal"] = r.flag("faceNormal")
		settings["faceShadow"] = r.flag("faceShadow")
		settings["lineColorG"] = r.number("lineColorG")
		settings["ambientShadow"] = r.shortColor()
	}
	if r.code >= 500 {
		settings["lineWidthG"] = r.number("lineWidthG")
		settings["rampG"] = r.integer()
		settings["ambientShadowG"] = r.number("ambientShadowG")
	}
	if r.code >= 1010000 {
		settings["shaderType"] = r.integer()
	}
	if r.code >= 1010200 {
		settings["skyInfo"] = sceneMessagePack(r.bytesWithLength("skyInfo", false, 8<<20))
	}
	env.Cameras = append(env.Cameras, r.camera("current"))
	for i := range 10 {
		env.Cameras = append(env.Cameras, r.camera(i))
	}
	env.Lights["character"] = r.light()
	mapLight := r.light()
	env.Lights["map"] = mapLight
	mapLight["type"] = r.integer()
	env.Audio["bgm"] = map[string]any{"repeat": r.integer(), "no": r.integer(), "play": r.flag("bgm play")}
	env.Audio["env"] = map[string]any{"repeat": r.integer(), "no": r.integer(), "play": r.flag("env play")}
	env.Audio["outside"] = map[string]any{"repeat": r.integer(), "fileName": r.takeText(1 << 20), "play": r.flag("outside play")}
	env.Background = r.takeText(4096)
	env.Frame = r.takeText(4096)
	env.Tail = r.takeText(4096)
	settings["background"], settings["frame"], settings["tail"] = env.Background, env.Frame, env.Tail
	if r.pos < payload.Size() {
		readScenePluginTail(&r, &env)
	}
	return env
}

func (r *sceneDecoder) camera(slot any) map[string]any {
	version := r.integer()
	data := map[string]any{
		"slot": slot, "version": version, "position": sceneXYZ(r.vector()), "rotation": sceneXYZ(r.vector()),
	}
	if version == 1 {
		data["deprecated_distance"] = r.number("camera old distance")
		data["distance"] = sceneXYZ([3]float64{})
	} else {
		data["distance"] = sceneXYZ(r.vector())
	}
	data["fieldOfView"] = r.number("camera fov")
	return data
}

func (r *sceneDecoder) light() map[string]any {
	return map[string]any{
		"color": r.color(), "intensity": r.number("light intensity"),
		"rot": [2]float64{r.number("light rot0"), r.number("light rot1")}, "shadow": r.flag("light shadow"),
	}
}

func readScenePluginTail(r *sceneDecoder, env *sceneObjectStream) {
	var reason string
	defer func() {
		if reason != "" {
			env.ModHeader = ""
		}
	}()
	defer sceneDecodeFailure(&reason)
	env.ModHeader = r.shortText("mod header")
	env.PluginData["header"] = env.ModHeader
	if r.payload.Size()-r.pos >= 4 {
		env.PluginData["unknown"] = r.integer()
	}
	if r.payload.Size()-r.pos >= 4 {
		env.PluginData["data"] = sceneMessagePack(r.bytesWithLength("mod data", false, 128<<20))
	}
	if remaining := r.payload.Size() - r.pos; remaining > 0 {
		env.PluginData["tail"] = sceneByteSummary(io.NewSectionReader(r.payload, r.pos, remaining))
	}
}
