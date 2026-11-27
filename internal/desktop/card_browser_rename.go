package desktop

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf16"

	"golang.org/x/text/cases"
	"golang.org/x/text/language"
)

type CardBrowserRenameOptions struct {
	Mode     string `json:"mode"`
	Template string `json:"template"`
	Find     string `json:"find"`
	Replace  string `json:"replace"`
	Prefix   string `json:"prefix"`
	Suffix   string `json:"suffix"`
	Case     string `json:"case"`
	Start    int    `json:"start"`
	Step     int    `json:"step"`
	Pad      int    `json:"pad"`
}

var browserNumberFormat = regexp.MustCompile(`^(0?)([1-9][0-9]?)?d$`)

func browserRenameTemplate(format, filename, stem string, counter int, padding int) (string, error) {
	number := strconv.Itoa(counter)
	values := map[string]string{"n": number, "number": fmt.Sprintf("%0*d", padding, counter), "name": filename, "stem": stem}
	var result strings.Builder
	for len(format) > 0 {
		start := strings.IndexAny(format, "{}")
		if start < 0 {
			result.WriteString(format)
			break
		}
		result.WriteString(format[:start])
		format = format[start:]
		if len(format) > 1 && format[0] == format[1] {
			result.WriteByte(format[0])
			format = format[2:]
			continue
		}
		end := strings.IndexByte(format, '}')
		if format[0] != '{' || end <= 1 {
			return "", errors.New("模板中的花括号不成对")
		}
		field, spec, formatted := strings.Cut(format[1:end], ":")
		value, exists := values[field]
		if !exists {
			return "", fmt.Errorf("模板含有未知字段 %q", field)
		}
		if formatted && spec != "" {
			numberFormat := browserNumberFormat.FindStringSubmatch(spec)
			if field != "n" || numberFormat == nil {
				return "", fmt.Errorf("模板字段 %q 的格式无效", field)
			}
			width, _ := strconv.Atoi(numberFormat[2])
			if numberFormat[1] == "0" {
				value = fmt.Sprintf("%0*d", width, counter)
			} else {
				value = fmt.Sprintf("%*d", width, counter)
			}
		}
		result.WriteString(value)
		format = format[end+1:]
	}
	return result.String(), nil
}

func (options CardBrowserRenameOptions) filename(source string, index int) (string, error) {
	filename := filepath.Base(source)
	ext := filepath.Ext(filename)
	stem := strings.TrimSuffix(filename, ext)
	var proposed string
	switch options.Mode {
	case "template":
		if strings.TrimSpace(options.Template) == "" || options.Start < 0 || options.Start > 999999 ||
			options.Step < 1 || options.Step > 999999 || options.Pad < 0 || options.Pad > 12 {
			return "", errors.New("请填写模板和有效的起始编号、步长及补零位数")
		}
		var err error
		proposed, err = browserRenameTemplate(strings.TrimSpace(options.Template), filename, stem, options.Start+index*options.Step, options.Pad)
		if err != nil {
			return "", err
		}
	case "replace":
		if options.Find == "" {
			return "", errors.New("请输入要查找的文字")
		}
		proposed = strings.ReplaceAll(stem, options.Find, options.Replace)
	case "affix":
		proposed = options.Prefix + stem + options.Suffix
	case "case":
		switch options.Case {
		case "lower":
			proposed = strings.ToLower(stem)
		case "upper":
			proposed = strings.ToUpper(stem)
		case "title":
			proposed = cases.Title(language.Und).String(stem)
		default:
			return "", errors.New("大小写转换方式无效")
		}
	default:
		return "", errors.New("批量重命名方式无效")
	}
	return browserRenameFilename(source, proposed)
}

func browserRenameFilename(source, proposed string) (string, error) {
	ext := filepath.Ext(source)
	proposed = strings.Trim(strings.TrimSpace(proposed), "\"")
	if proposed == "" || proposed != strings.TrimRight(proposed, " .") || strings.ContainsAny(proposed, `<>:"/\|?*`) ||
		strings.ContainsFunc(proposed, unicode.IsControl) {
		return "", errors.New("生成的文件名为空或含有无效字符")
	}
	if suffix := filepath.Ext(proposed); suffix == "" || suffix == proposed {
		proposed += ext
	} else if !strings.EqualFold(suffix, ext) {
		return "", fmt.Errorf("请保留原文件后缀 %s", ext)
	}
	if !filepath.IsLocal(proposed) || len(utf16.Encode([]rune(proposed))) > 255 {
		return "", errors.New("生成的文件名无效或过长")
	}
	return proposed, nil
}

func browserBatchRenameTarget(source string, index int, options CardBrowserRenameOptions, reserved map[string]bool) (string, error) {
	name, err := options.filename(source, index)
	if err != nil {
		return "", err
	}
	return browserRenameTarget(source, name, reserved)
}

func browserRenameTarget(source, name string, reserved map[string]bool) (string, error) {
	target := filepath.Join(filepath.Dir(source), name)
	key := cardBrowserPathKey(target)
	if reserved[key] {
		return "", fmt.Errorf("批量操作生成了重复文件名：%s", name)
	}
	reserved[key] = true
	if !sameModPath(source, target) {
		if _, err := os.Lstat(target); err == nil {
			return "", fmt.Errorf("目标文件已存在：%s", name)
		} else if !errors.Is(err, os.ErrNotExist) {
			return "", err
		}
	}
	return target, nil
}
