from PIL import Image
from collections import Counter

img = Image.open('image.png')
print(f'Size: {img.size}, Mode: {img.mode}')

# Sample colors
pixels = list(img.getdata())
colors = Counter(pixels)
print('Top 10 colors:')
for c, n in colors.most_common(10):
    print(f'  {c}: {n} pixels')

# Check if mostly transparent/blank
transparent = sum(1 for p in pixels if p[3] == 0)
print(f'\nTransparent pixels: {transparent}/{len(pixels)} ({transparent/len(pixels)*100:.1f}%)')

# Check non-transparent region
non_trans = [(i % img.size[0], i // img.size[0]) for i, p in enumerate(pixels) if p[3] > 0]
if non_trans:
    xs = [p[0] for p in non_trans]
    ys = [p[1] for p in non_trans]
    print(f'Non-transparent region: x[{min(xs)}-{max(xs)}], y[{min(ys)}-{max(ys)}]')
else:
    print('Image is fully transparent!')