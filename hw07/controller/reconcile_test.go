package main

import "testing"

type recorder struct {
	created, removed, patched int
}

func (r *recorder) create(*object) error { r.created++; return nil }
func (r *recorder) remove(*object) error { r.removed++; return nil }
func (r *recorder) setStatus(o *object, s status) error {
	r.patched++
	o.Status = &s
	return nil
}

func TestReconcileGarland(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name    string
		change  func(*object)
		count   int
		deletes int
		ready   bool
	}{
		{name: "converged", change: func(*object) {}, count: 1, ready: true},
		{name: "wrong size", change: func(b *object) { b.Spec.Size = 31 }, count: 1, deletes: 1},
		{
			name: "mislabelled", count: 1, deletes: 1,
			change: func(b *object) { b.Meta.Labels["newyear.example.com/garland"] = "other" },
		},
		{name: "foreign uid", change: func(b *object) { b.Meta.Owners[0].UID = "other" }},
		{name: "unowned", change: func(b *object) { b.Meta.Owners = []owner{} }},
		{name: "pending", change: func(b *object) { b.Status = nil }, count: 1},
		{name: "deleting", change: func(b *object) { b.Meta.Deleting = "now" }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			g := &object{
				Kind: "Garland", Meta: metadata{Name: "g", UID: "uid"},
				Spec: spec{Size: 30, Colors: []string{"blue"}, Count: 1},
			}
			children := balls(g)
			b := children["g-0"]
			yes := true
			b.Status = &status{Ready: &yes}
			tc.change(b)
			r := &recorder{}
			p := pass{writer: r, problems: map[string]bool{}}
			p.garlands(objects{"g": g}, children)
			if *g.Status.Balls != tc.count || *g.Status.Ready != tc.ready {
				t.Errorf("unexpected balls=%d, ready=%t", *g.Status.Balls, *g.Status.Ready)
			}
			if r.removed != tc.deletes || r.created != 0 {
				t.Errorf("unexpected mutations: %+v", r)
			}
			if tc.ready {
				p.garlands(objects{"g": g}, children)
				if r.patched != 1 {
					t.Error("status rewritten after convergence")
				}
			}
		})
	}
}

func TestExplicitBallStatus(t *testing.T) {
	t.Parallel()
	r := &recorder{}
	p := pass{writer: r, problems: map[string]bool{}}
	no := false
	p.leaves(objects{"b": {Kind: "Ball", Status: &status{Ready: &no}}})
	if r.patched != 0 {
		t.Fatal("overrode explicit ready=false")
	}
}
