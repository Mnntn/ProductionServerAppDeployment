package main

import (
	"strconv"
	"strings"
)

func child(parent *object, kind, name string) *object {
	ref := owner{
		Version: version, Kind: parent.Kind, Name: parent.Meta.Name, UID: parent.Meta.UID,
		Controller: true, Block: true,
	}
	labels := map[string]string{
		"app": strings.ToLower(kind),
		"newyear.example.com/" + strings.ToLower(parent.Kind): parent.Meta.Name,
	}
	return &object{
		Version: version, Kind: kind,
		Meta: metadata{Name: name, Labels: labels, Owners: []owner{ref}},
	}
}

func decorations(tree *object) (objects, objects) {
	garlands := make(objects, tree.Spec.Garlands)
	stars := objects{}
	for i := range tree.Spec.Garlands {
		name := tree.Meta.Name + "-garland-" + strconv.Itoa(i)
		g := child(tree, "Garland", name)
		g.Spec = spec{Count: 5, Size: tree.Spec.GarlandSize, Colors: []string{"red", "gold", "blue"}, Spacing: 15}
		garlands[name] = g
	}
	if tree.Spec.Star {
		name := tree.Meta.Name + "-star"
		s := child(tree, "Star", name)
		s.Spec = spec{Size: max(10, tree.Spec.Height/10), Color: "gold", Glow: true}
		stars[name] = s
	}
	return garlands, stars
}

func balls(garland *object) objects {
	s := garland.Spec
	result := make(objects, s.Count)
	for i := range s.Count {
		color := s.Colors[i%len(s.Colors)]
		// Omit impossible slots, preserving both the original indices and the target count.
		if color == "gold" && s.Size < 20 {
			continue
		}
		name := garland.Meta.Name + "-" + strconv.Itoa(i)
		b := child(garland, "Ball", name)
		b.Spec = spec{Size: s.Size, Color: color}
		result[name] = b
	}
	return result
}
