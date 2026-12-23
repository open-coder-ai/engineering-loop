# import-spec, step 5: a split's name and feature names (layout 2)

For a split:

- The split name is `basename [out]`: 1 to 40 characters, lowercase letters and digits with single hyphens, not
  `checks design ref project features shared con prn aux nul com1-9 lpt1-9` or starting `repair-`, not starting digits
  and a hyphen. Stop: `[name] is not a split name: lowercase letters, digits and single hyphens, not one the layout
  keeps`. If `[out]/split.md` exists and does not say `kind: project`, stop: `[out] is a single split: it takes no
  project documents`.
- Each item becomes a feature, named from its title: lowercase, each run of other characters one hyphen, trimmed,
  cut to 48. It must be 3 to 48 characters of the same grammar and not reserved; otherwise `feature-[n]`. A name used
  twice here gets `-2`, `-3` (the base cut to 46). A name that is already a `<split>/<name>/feature.md` of this project
  (look in every sibling split) is refused and nothing is written: `the feature name [name] (from the item '[title]')
  is already a feature of this project, in [split]; rename the item in the source, a feature name is unique in a
  project`.
- In every open question, say `W[nnn]` as the feature name of item nnn. Add `each item became a feature folder named
  from its title ([names, comma separated]); rename any folder you want named otherwise before the first commit: the
  name is the id the loop runs by`.
