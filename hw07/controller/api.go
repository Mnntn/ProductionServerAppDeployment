package main

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

const (
	version = "newyear.example.com/v1"
	baseURL = "https://kubernetes.default.svc/apis/" + version + "/namespaces/newyear/"
	account = "/var/run/secrets/kubernetes.io/serviceaccount/"
)

type owner struct {
	Version    string `json:"apiVersion"`
	Kind       string `json:"kind"`
	Name       string `json:"name"`
	UID        string `json:"uid"`
	Controller bool   `json:"controller"`
	Block      bool   `json:"blockOwnerDeletion"`
}

type metadata struct {
	Name     string            `json:"name"`
	UID      string            `json:"uid,omitempty"`
	Revision string            `json:"resourceVersion,omitempty"`
	Deleting string            `json:"deletionTimestamp,omitempty"`
	Labels   map[string]string `json:"labels,omitempty"`
	Owners   []owner           `json:"ownerReferences,omitempty"`
}

// Only children are posted. Tree fields are read from the API, including its defaults.
type spec struct {
	Size        int      `json:"size,omitempty"`
	Color       string   `json:"color,omitempty"`
	Glow        bool     `json:"glow,omitempty"`
	Count       int      `json:"count,omitempty"`
	Colors      []string `json:"colors,omitempty"`
	Spacing     int      `json:"spacing,omitempty"`
	Height      int      `json:"height,omitempty"`
	Garlands    int      `json:"garlands,omitempty"`
	Star        bool     `json:"star,omitempty"`
	GarlandSize int      `json:"garlandSize,omitempty"`
}

type status struct {
	Ready    *bool `json:"ready,omitempty"`
	Balls    *int  `json:"balls,omitempty"`
	Garlands *int  `json:"garlands,omitempty"`
	Star     *bool `json:"star,omitempty"`
}

type object struct {
	Version string   `json:"apiVersion"`
	Kind    string   `json:"kind"`
	Meta    metadata `json:"metadata"`
	Spec    spec     `json:"spec"`
	Status  *status  `json:"status,omitempty"`
}

func (o *object) path() string {
	return strings.ToLower(o.Kind) + "s/" + o.Meta.Name
}

type api struct {
	client *http.Client
}

func inCluster() (*api, error) {
	ca, err := os.ReadFile(account + "ca.crt")
	if err != nil {
		return nil, err
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(ca) {
		return nil, errors.New("invalid k8s CA")
	}
	transport := &http.Transport{
		TLSClientConfig: &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12},
	}
	return &api{client: &http.Client{Transport: transport, Timeout: 5 * time.Second}}, nil
}

func (a *api) request(method, path string, body any) ([]byte, error) {
	// Tokens in the projected service account volume rotate while the pod runs.
	token, err := os.ReadFile(account + "token")
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	if body != nil {
		if err := json.NewEncoder(&buf).Encode(body); err != nil {
			return nil, err
		}
	}
	req, err := http.NewRequest(method, baseURL+path, &buf)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
	req.Header.Set("Content-Type", "application/json")
	if method == http.MethodPatch {
		req.Header.Set("Content-Type", "application/merge-patch+json")
	}
	res, err := a.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	data, err := io.ReadAll(res.Body)
	if err != nil {
		return nil, err
	}
	if res.StatusCode >= 300 {
		return nil, fmt.Errorf(
			"%s %s: %s: %s",
			method,
			path,
			res.Status,
			bytes.TrimSpace(data),
		)
	}
	return data, nil
}

type objects map[string]*object

func (a *api) list(kind string) (objects, error) {
	data, err := a.request(http.MethodGet, strings.ToLower(kind)+"s", nil)
	if err != nil {
		return nil, err
	}
	var list struct {
		Items []*object `json:"items"`
	}
	if err := json.Unmarshal(data, &list); err != nil {
		return nil, err
	}
	result := make(objects, len(list.Items))
	for _, item := range list.Items {
		result[item.Meta.Name] = item
	}
	return result, nil
}

func (a *api) create(child *object) error {
	_, err := a.request(http.MethodPost, strings.ToLower(child.Kind)+"s", child)
	return err
}

func (a *api) remove(child *object) error {
	// A stale snapshot must never delete a replacement with the same name.
	conditions := map[string]string{"uid": child.Meta.UID, "resourceVersion": child.Meta.Revision}
	_, err := a.request(http.MethodDelete, child.path(), map[string]any{"preconditions": conditions})
	return err
}

func (a *api) setStatus(o *object, next status) error {
	patch := map[string]any{
		"metadata": map[string]string{"resourceVersion": o.Meta.Revision},
		"status":   next,
	}
	data, err := a.request(http.MethodPatch, o.path()+"/status", patch)
	if err != nil {
		return err
	}
	// Keep the new resourceVersion for any subsequent conditional delete.
	return json.Unmarshal(data, o)
}
