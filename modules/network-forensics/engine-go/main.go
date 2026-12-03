// NetworkCore owns proxy rule evaluation and JavaScript execution. It is a
// private stdio component of the module, not a network service or a desktop shell.
package main

import (
	"bufio"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"regexp"
	"runtime/debug"
	"strings"
	"time"

	"github.com/dop251/goja"
)

type Filter struct {
	Method   []string `json:"method"`
	Rule     []string `json:"rule"`
	RuleType int      `json:"ruleType"`
}
type Config struct {
	Filter    Filter `json:"captureFilter"`
	Script    string `json:"script"`
	Format    string `json:"scriptFormat"`
	Enabled   bool   `json:"scriptEnabled"`
	ScriptURL string `json:"scriptUrlFilter"`
}
type compiledFilter struct {
	methods map[string]bool
	rules   []*regexp.Regexp
}

func compileFilter(f Filter) (*compiledFilter, error) {
	if f.RuleType != 0 && f.RuleType != 1 {
		return nil, errors.New("URL 规则类型无效")
	}
	if len(f.Rule) > 32 || len(f.Method) > 32 {
		return nil, errors.New("最多 32 条 URL 规则和方法")
	}
	out := &compiledFilter{methods: map[string]bool{}}
	for _, m := range f.Method {
		if !regexp.MustCompile(`^[A-Z][A-Z0-9_-]{0,31}$`).MatchString(m) {
			return nil, errors.New("HTTP 方法无效")
		}
		out.methods[m] = true
	}
	for _, p := range f.Rule {
		if len(p) == 0 || len(p) > 1024 {
			return nil, errors.New("每条 URL 规则须为 1–1024 字节")
		}
		expression := p
		if f.RuleType == 0 {
			expression = "^" + strings.ReplaceAll(strings.ReplaceAll(regexp.QuoteMeta(p), `\*`, ".*"), `\?`, ".") + "$"
		}
		r, err := regexp.Compile(expression)
		if err != nil {
			return nil, fmt.Errorf("URL 正则无效: %w", err)
		}
		out.rules = append(out.rules, r)
	}
	return out, nil
}
func (f *compiledFilter) matches(url, method string) bool {
	if len(f.methods) > 0 && !f.methods[method] {
		return false
	}
	if len(f.rules) == 0 {
		return true
	}
	for _, r := range f.rules {
		if r.MatchString(url) {
			return true
		}
	}
	return false
}

type core struct {
	config               Config
	filter, scriptFilter *compiledFilter
	vm                   *goja.Runtime
	logs                 []string
	revision             int
}

func (c *core) bounded(fn func() error) error {
	finished := make(chan struct{})
	timer := time.AfterFunc(250*time.Millisecond, func() { c.vm.Interrupt("脚本执行超过 250 ms"); close(finished) })
	defer func() {
		if !timer.Stop() {
			<-finished
		}
		c.vm.ClearInterrupt()
	}()
	return fn()
}
func newCore(config Config, revision int) (*core, error) {
	if len(config.Script) > 65536 {
		return nil, errors.New("脚本上限 64 KiB")
	}
	if config.Format != "sniffmaster" && config.Format != "packagetrace" {
		return nil, errors.New("脚本格式无效")
	}
	filter, err := compileFilter(config.Filter)
	if err != nil {
		return nil, err
	}
	sf := Filter{}
	if config.ScriptURL != "" {
		sf.Rule = []string{config.ScriptURL}
	}
	scriptFilter, err := compileFilter(sf)
	if err != nil {
		return nil, err
	}
	c := &core{config: config, filter: filter, scriptFilter: scriptFilter, revision: revision, vm: goja.New()}
	c.vm.SetMaxCallStackSize(128)
	log := func(call goja.FunctionCall) goja.Value {
		if len(c.logs) < 50 {
			parts := []string{}
			for _, arg := range call.Arguments {
				v := arg.String()
				if len(v) > 2048 {
					v = v[:2048]
				}
				parts = append(parts, v)
			}
			c.logs = append(c.logs, strings.Join(parts, " "))
		}
		return goja.Undefined()
	}
	c.vm.Set("console", map[string]interface{}{"log": log, "info": log, "warn": log, "error": log, "debug": log})
	c.vm.Set("print", log)
	c.vm.Set("atob", func(call goja.FunctionCall) goja.Value {
		data, err := base64.StdEncoding.DecodeString(call.Argument(0).String())
		if err != nil {
			panic(c.vm.NewTypeError("Base64 无效"))
		}
		runes := make([]rune, len(data))
		for i, b := range data {
			runes[i] = rune(b)
		}
		return c.vm.ToValue(string(runes))
	})
	c.vm.Set("btoa", func(call goja.FunctionCall) goja.Value {
		data := []byte{}
		for _, r := range call.Argument(0).String() {
			if r > 255 {
				panic(c.vm.NewTypeError("btoa 需要字节字符串"))
			}
			data = append(data, byte(r))
		}
		return c.vm.ToValue(base64.StdEncoding.EncodeToString(data))
	})
	err = c.bounded(func() error { _, err := c.vm.RunString(config.Script); return err })
	if err != nil {
		return nil, fmt.Errorf("脚本初始化失败: %w", err)
	}
	return c, nil
}

type Request struct {
	Op     string                 `json:"op"`
	Config Config                 `json:"config"`
	URL    string                 `json:"url"`
	Method string                 `json:"method"`
	Phase  string                 `json:"phase"`
	Value  map[string]interface{} `json:"value"`
}

func (c *core) transform(r Request) (map[string]interface{}, error) {
	result := map[string]interface{}{"applied": false, "value": r.Value, "revision": c.revision, "logs": []string{}}
	if !c.config.Enabled || c.config.Script == "" || !c.scriptFilter.matches(r.URL, r.Method) {
		return result, nil
	}
	if r.Phase != "handleRequest" && r.Phase != "handleResponse" {
		return nil, errors.New("脚本阶段无效")
	}
	c.logs = nil
	err := c.bounded(func() error {
		if f, ok := goja.AssertFunction(c.vm.Get("filterUrl")); ok && c.config.Format == "sniffmaster" {
			value, err := f(goja.Undefined())
			if err != nil {
				return err
			}
			var patterns []string
			if err = c.vm.ExportTo(value, &patterns); err != nil {
				return errors.New("filterUrl() 必须返回 URL 规则数组")
			}
			filter, err := compileFilter(Filter{Rule: patterns})
			if err != nil {
				return err
			}
			if !filter.matches(r.URL, r.Method) {
				return nil
			}
		}
		fn, ok := goja.AssertFunction(c.vm.Get(r.Phase))
		if !ok {
			return nil
		}
		// JSON creates ordinary mutable JavaScript objects, including header arrays.
		input, err := json.Marshal(r.Value)
		if err != nil {
			return err
		}
		value, err := c.vm.RunString("(" + string(input) + ")")
		if err != nil {
			return err
		}
		output, err := fn(goja.Undefined(), value)
		if err != nil {
			return err
		}
		if goja.IsUndefined(output) || goja.IsNull(output) {
			return errors.New("脚本必须返回请求或响应对象")
		}
		stringify, _ := goja.AssertFunction(c.vm.Get("JSON").ToObject(c.vm).Get("stringify"))
		encoded, err := stringify(goja.Undefined(), output)
		if err != nil {
			return err
		}
		var modified map[string]interface{}
		if err = json.Unmarshal([]byte(encoded.String()), &modified); err != nil || modified == nil {
			return errors.New("脚本必须返回 JSON 对象")
		}
		result["value"] = modified
		result["applied"] = true
		return nil
	})
	result["logs"] = append([]string{}, c.logs...)
	if err != nil {
		return nil, err
	}
	return result, nil
}
func main() {
	debug.SetMemoryLimit(128 * 1024 * 1024)
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 65536), 96*1024*1024)
	writer := json.NewEncoder(os.Stdout)
	var current *core
	revision := 0
	for scanner.Scan() {
		var r Request
		var result interface{}
		err := json.Unmarshal(scanner.Bytes(), &r)
		if err == nil {
			switch r.Op {
			case "configure":
				var next *core
				next, err = newCore(r.Config, revision+1)
				if err == nil {
					current = next
					revision++
					result = map[string]interface{}{"revision": revision, "engine": "go/goja", "config": r.Config}
				}
			case "match":
				if current == nil {
					err = errors.New("引擎尚未配置")
				} else {
					result = map[string]interface{}{"allowed": current.filter.matches(r.URL, r.Method), "revision": revision}
				}
			case "transform":
				if current == nil {
					err = errors.New("引擎尚未配置")
				} else {
					result, err = current.transform(r)
				}
			default:
				err = errors.New("未知核心命令")
			}
		}
		response := map[string]interface{}{"ok": err == nil}
		if err != nil {
			response["error"] = err.Error()
		} else {
			response["result"] = result
		}
		if writer.Encode(response) != nil {
			return
		}
	}
}
