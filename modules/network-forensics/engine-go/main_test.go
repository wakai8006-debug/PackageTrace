package main

import (
	"strings"
	"testing"
	"time"
)

func TestSyntheticCallbackFixture(t *testing.T) {
	c, err := newCore(Config{Format: "sniffmaster", Enabled: true, Script: `
      function filterUrl(){return ["https://example.invalid/fixture"]}
      function handleResponse(r){r.Body="[fixture]";r.StatusCode=200;r.Header["set-cookie"]=["a=1","b=2"];return r}
    `}, 1)
	if err != nil {
		t.Fatal(err)
	}
	result, err := c.transform(Request{Phase: "handleResponse", URL: "https://example.invalid/fixture", Method: "GET", Value: map[string]interface{}{"URL": "https://example.invalid/fixture", "Header": map[string]interface{}{}, "Body": "{fixture}", "IsBase64Body": false, "StatusCode": 404}})
	if err != nil {
		t.Fatal(err)
	}
	value := result["value"].(map[string]interface{})
	if value["Body"] != "[fixture]" || value["StatusCode"] != float64(200) {
		t.Fatal(value)
	}
}

func TestFilterContracts(t *testing.T) {
	for _, tc := range []struct {
		filter      Filter
		url, method string
		want        bool
	}{
		{Filter{Method: []string{"GET", "HEAD"}, Rule: []string{"*/one", "*/two"}}, "https://example.invalid/two", "HEAD", true},
		{Filter{Method: []string{"GET"}, Rule: []string{"*"}}, "https://example.invalid/", "POST", false},
		{Filter{Rule: []string{`/v[12]/[0-9]+$`}, RuleType: 1}, "https://example.invalid/v2/123", "OPTIONS", true},
		{Filter{}, "https://example.invalid/", "CONNECT", true},
	} {
		f, err := compileFilter(tc.filter)
		if err != nil {
			t.Fatal(err)
		}
		if f.matches(tc.url, tc.method) != tc.want {
			t.Fatalf("unexpected match: %+v", tc)
		}
	}
	if _, err := compileFilter(Filter{Rule: []string{"["}, RuleType: 1}); err == nil {
		t.Fatal("invalid regexp accepted")
	}
}
func TestOriginalScriptContract(t *testing.T) {
	c, err := newCore(Config{Format: "sniffmaster", Enabled: true, Script: `function filterUrl(){return ["*/keep"]} function handleResponse(r){r.Header["set-cookie"]=["a=1","b=2"];r.StatusCode=201;r.Body=btoa(atob(r.Body)+String.fromCharCode(255)); console.log("changed");return r}`}, 1)
	if err != nil {
		t.Fatal(err)
	}
	r := Request{Phase: "handleResponse", URL: "https://example.invalid/keep", Method: "POST", Value: map[string]interface{}{"URL": "https://example.invalid/keep", "Header": map[string]interface{}{}, "StatusCode": 200, "Body": "AA==", "IsBase64Body": true}}
	result, err := c.transform(r)
	if err != nil {
		t.Fatal(err)
	}
	value := result["value"].(map[string]interface{})
	if value["Body"] != "AP8=" || value["StatusCode"] != float64(201) {
		t.Fatal(value)
	}
	if len(value["Header"].(map[string]interface{})["set-cookie"].([]interface{})) != 2 {
		t.Fatal(value)
	}
	if !strings.Contains(strings.Join(result["logs"].([]string), " "), "changed") {
		t.Fatal("missing script log")
	}
	r.URL = "https://example.invalid/skip"
	result, err = c.transform(r)
	if err != nil || result["applied"] != false {
		t.Fatal("filterUrl not respected", err, result)
	}
}
func TestBoundedExecution(t *testing.T) {
	start := time.Now()
	if _, err := newCore(Config{Format: "sniffmaster", Script: "while(true){}"}, 1); err == nil {
		t.Fatal("unbounded script accepted")
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("timeout too slow")
	}
	c, err := newCore(Config{Format: "sniffmaster", Enabled: true, Script: `function handleRequest(r){Object.defineProperty(r,"Body",{enumerable:true,get:function(){while(true){}}});return r}`}, 1)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = c.transform(Request{Phase: "handleRequest", Value: map[string]interface{}{}}); err == nil {
		t.Fatal("output getter escaped deadline")
	}
}
