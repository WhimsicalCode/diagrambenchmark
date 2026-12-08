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
   label, so that they cover text or outlines; and text that a connector runs straight
   through, so the words are struck through (a label drawn on its own line with no gap
   around it, or any text placed on a line).
3. overlapping_shapes: pairs of shapes that overlap each other. A shape drawn inside a
   container doesn't count.
4. text_cut_off: shapes whose text can't be read in full, because it is cut off, spills
   outside the shape, or is covered by another shape. Text covered by a connector label
   is counted in 2, not here.
5. crossings: places where two connectors cross each other. Two connectors joining at a
   shape they share don't count.

For each question, give the count, and in "where" the shapes or labels involved, in a
few words, so a person can check. Leave "where" empty when the count is 0.

In "places", give one box per flaw you counted, around the flaw, so it can be marked on the
image: [left, top, right, bottom] as fractions of the image's width and height, from 0
(left or top edge) to 1 (right or bottom edge). Leave "places" empty when the count is 0.
