package main

import (
	"fmt"
	"log"
	"reflect"
	"slices"
)

type writer interface {
	create(*object) error
	remove(*object) error
	setStatus(*object, status) error
}

type pass struct {
	writer
	problems map[string]bool
}

func (p *pass) check(err error) {
	if err != nil {
		p.problems[err.Error()] = true
	}
}

func (p *pass) publish(o *object, next status) {
	if reflect.DeepEqual(o.Status, &next) {
		return
	}
	p.check(p.setStatus(o, next))
}

func (p *pass) leaves(items objects) {
	ready := true
	for _, o := range items {
		if o.Meta.Deleting != "" {
			continue
		}
		// The sample Ball controller initializes only a missing readiness flag.
		if o.Kind == "Ball" && o.Status != nil && o.Status.Ready != nil {
			continue
		}
		p.publish(o, status{Ready: &ready})
	}
}

type children struct {
	all      objects
	byParent map[string]objects
}

// Index the LIST once per kind. Unlabelled or mislabelled children are also
// considered under their controller's name, so label drift can be repaired.
func group(items objects, label string) children {
	c := children{all: items, byParent: map[string]objects{}}
	for name, o := range items {
		parent := o.Meta.Labels["newyear.example.com/"+label]
		for _, ref := range o.Meta.Owners {
			if ref.Controller && ref.Version == version && ref.Name != parent {
				parent = ref.Name
			}
		}
		if parent == "" {
			continue
		}
		if c.byParent[parent] == nil {
			c.byParent[parent] = objects{}
		}
		c.byParent[parent][name] = o
	}
	return c
}

func ownedBy(o, parent *object) bool {
	for _, ref := range o.Meta.Owners {
		sameOwner := ref.UID == parent.Meta.UID && ref.Name == parent.Meta.Name
		sameType := ref.Kind == parent.Kind && ref.Version == version
		if ref.Controller && sameOwner && sameType {
			return true
		}
	}
	return false
}

func matches(o, target *object) bool {
	for key, value := range target.Meta.Labels {
		if o.Meta.Labels[key] != value {
			return false
		}
	}
	return slices.Contains(o.Meta.Owners, target.Meta.Owners[0]) && reflect.DeepEqual(o.Spec, target.Spec)
}

type inventory struct {
	count int
	ready bool
}

// Count observed objects, never successful POST requests. A replacement becomes
// ready only after the next LIST sees the expected child with ready=true.
func (p *pass) sync(parent *object, actual children, desired objects) inventory {
	state := inventory{ready: true}
	for name, o := range actual.byParent[parent.Meta.Name] {
		if !ownedBy(o, parent) {
			continue
		}
		if o.Meta.Deleting != "" {
			state.ready = false
			continue
		}
		state.count++
		target := desired[name]
		if target == nil || !matches(o, target) {
			state.ready = false
			p.check(p.remove(o))
			continue
		}
		if o.Status == nil || o.Status.Ready == nil || !*o.Status.Ready {
			state.ready = false
		}
	}
	for name, target := range desired {
		o := actual.all[name]
		if o == nil {
			state.ready = false
			p.check(p.create(target))
			continue
		}
		if !ownedBy(o, parent) {
			state.ready = false
			p.check(fmt.Errorf("%s already exists with another owner", o.path()))
		}
	}
	return state
}

func (p *pass) garlands(items, current objects) {
	existing := group(current, "garland")
	for _, g := range items {
		if g.Meta.Deleting != "" {
			continue
		}
		desired := balls(g)
		state := p.sync(g, existing, desired)
		if len(desired) != g.Spec.Count {
			state.ready = false
			p.check(fmt.Errorf("%s: gold requires size >= 20 (size=%d)", g.path(), g.Spec.Size))
		}
		p.publish(g, status{Balls: &state.count, Ready: &state.ready})
	}
}

func (p *pass) trees(items, currentGarlands, currentStars objects) {
	garlands := group(currentGarlands, "tree")
	stars := group(currentStars, "tree")
	for _, t := range items {
		if t.Meta.Deleting != "" {
			continue
		}
		wantGarlands, wantStars := decorations(t)
		g := p.sync(t, garlands, wantGarlands)
		s := p.sync(t, stars, wantStars)
		hasStar := s.count > 0
		ready := g.ready && s.ready
		p.publish(t, status{Garlands: &g.count, Star: &hasStar, Ready: &ready})
	}
}

func (a *api) reconcile(localBall bool) map[string]bool {
	p := pass{writer: a, problems: map[string]bool{}}
	all := make(map[string]objects, 4)
	for _, kind := range []string{"Tree", "Garland", "Star", "Ball"} {
		items, err := a.list(kind)
		if err != nil {
			// A failed LIST must never look like an empty collection.
			p.check(err)
			return p.problems
		}
		all[kind] = items
	}
	if localBall {
		p.leaves(all["Ball"])
	}
	p.leaves(all["Star"])
	p.garlands(all["Garland"], all["Ball"])
	p.trees(all["Tree"], all["Garland"], all["Star"])
	return p.problems
}

func reportChanges(previous, current map[string]bool) {
	for msg := range current {
		if !previous[msg] {
			log.Print(msg)
		}
	}
}
