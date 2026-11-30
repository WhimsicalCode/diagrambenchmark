You are checking the layout of a diagram, shown as an image. Judge only what you can see.
Don't judge whether the content is right, the style, or the colours.

A shape is any box, diamond, circle or pill with text in it. A connector is a line or
arrow between two shapes; its label is the text on or next to it (for example "Yes").
Lines that frame or group several shapes (swimlanes, containers) aren't shapes.

Count each of these. When there are none, the count is 0. Count each flaw once, under
the question that fits it best.

1. connector_through_shape: places where a connector passes through a shape that is
   neither of its two ends. Running along a shape's edge doesn't count; crossing its
   inside does.
2. label_overlaps: connector labels that sit on top of a shape, or on top of another
   label, so that they cover text or outlines.
3. overlapping_shapes: pairs of shapes that overlap each other. A shape drawn inside a
   container doesn't count.
4. text_cut_off: shapes whose text can't be read in full, because it is cut off, spills
   outside the shape, or is covered by another shape. Text covered by a connector label
   is counted in 2, not here.
5. crossings: places where two connectors cross each other. Two connectors joining at a
   shape they share don't count.

Reply with JSON only, in this form:

{"connector_through_shape": {"count": 0, "where": ""},
 "label_overlaps": {"count": 0, "where": ""},
 "overlapping_shapes": {"count": 0, "where": ""},
 "text_cut_off": {"count": 0, "where": ""},
 "crossings": {"count": 0, "where": ""}}

In "where", name the shapes or labels involved, in a few words, so a person can check.
