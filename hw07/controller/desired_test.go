package main

import (
	"slices"
	"strconv"
	"testing"
)

func TestDecorations(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name     string
		height   int
		starSize int
	}{
		{name: "lower bound", height: 50, starSize: 10},
		{name: "integer division", height: 219, starSize: 21},
		{name: "upper bound", height: 500, starSize: 50},
	} {
		t.Run(tc.name, func(t *testing.T) {
			tree := &object{Kind: "Tree", Meta: metadata{Name: "main", UID: "tree-uid"},
				Spec: spec{Height: tc.height, Star: true, Garlands: 1, GarlandSize: 31}}
			garlands, stars := decorations(tree)
			g := garlands["main-garland-0"]
			palette := []string{"red", "gold", "blue"}
			if g == nil || g.Spec.Size != 31 || g.Spec.Count != 5 || !slices.Equal(g.Spec.Colors, palette) {
				t.Fatalf("unexpected garland: %+v", g)
			}
			s := stars["main-star"]
			if s == nil || s.Spec.Size != tc.starSize || s.Spec.Color != "gold" || !s.Spec.Glow {
				t.Fatalf("unexpected star: %+v", s)
			}
		})
	}
}

func TestBalls(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name string
		size int
		want []string
	}{
		{name: "gold allowed", size: 20, want: []string{"red", "gold", "blue", "red", "gold"}},
		{name: "preserve gaps", size: 19, want: []string{"red", "", "blue", "red", ""}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			g := &object{Kind: "Garland", Meta: metadata{Name: "g", UID: "garland-uid"},
				Spec: spec{Count: 5, Size: tc.size, Colors: []string{"red", "gold", "blue"}}}
			children := balls(g)
			for i, want := range tc.want {
				item := children["g-"+strconv.Itoa(i)]
				if want == "" && item == nil {
					continue
				}
				if item == nil || item.Spec.Color != want || item.Spec.Size != tc.size {
					t.Fatalf("ball %d: %+v", i, item)
				}
			}
		})
	}
}
