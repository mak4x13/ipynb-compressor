"""Streamlit Community Cloud entry point for the notebook compressor."""
import base64
import io
import json
from pathlib import Path

import streamlit as st
from nbformat.validator import iter_validate
from PIL import Image, ImageOps


def encode_image(payload, width, fmt, quality):
    """Return a resized base64 image, or None if it is best left alone."""
    encoded = "".join("".join(payload).split())
    raw = base64.b64decode(encoded, validate=True)
    with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as img:
        if img.width * img.height > 25_000_000 or img.is_animated:
            return None
        img = ImageOps.exif_transpose(img)
        if "A" in img.getbands() or "transparency" in img.info:
            img = img.convert("RGBA")
            if fmt == "JPEG":
                background = Image.new("RGB", img.size, "white")
                background.paste(img, mask=img.getchannel("A"))
                img = background
        else:
            img = img.convert("RGB")
        if img.width > width:
            height = max(1, round(img.height * width / img.width))
            img = img.resize((width, height), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        options = {"quality": quality} if fmt == "JPEG" else {}
        img.save(output, format=fmt, optimize=True, **options)
        return base64.b64encode(output.getvalue()).decode("ascii")


def compress_notebook(raw, width=800, fmt="JPEG", quality=80):
    """Edit only PNG/JPEG code outputs. Never run cells or write the upload to disk."""
    notebook = json.loads(raw)
    if not isinstance(notebook, dict) or notebook.get("nbformat") != 4:
        raise ValueError("Expected a version 4 notebook.")
    if next(iter_validate(notebook, relax_add_props=True), None) is not None:
        raise ValueError("Invalid notebook structure.")

    target = "image/" + fmt.lower()
    changed = skipped = kept = 0
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        for out in cell["outputs"]:
            data = out.get("data", {})
            keys = data.keys() & {"image/jpeg", "image/png"}
            if not keys:
                continue
            if len(keys) > 1:  # Avoid overwriting an alternate representation.
                skipped += 1
                continue
            source = keys.pop()
            metadata = out.get("metadata", {})
            if source != target and target in metadata:
                skipped += 1
                continue
            try:
                new = encode_image(data[source], width, fmt, quality)
            except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
                new = None
            if new is None:
                skipped += 1
            elif len(new) >= len("".join(data[source])):
                kept += 1
            else:
                del data[source]
                data[target] = new
                if source in metadata:
                    metadata[target] = metadata.pop(source)
                changed += 1

    result = raw
    if changed:
        candidate = json.dumps(notebook, ensure_ascii=False, separators=(",", ":")).encode()
        if len(candidate) < len(raw):
            result = candidate
        else:
            kept += changed
            changed = 0
    return result, changed, kept, skipped


def size(n):
    if n < 1000:
        return f"{n} B"
    if n < 1000**2:
        return f"{n / 1000:.1f} KB"
    return f"{n / 1000**2:.2f} MB"


def reset():
    st.session_state.pop("result", None)


def main():
    st.set_page_config(page_title="Notebook compressor", page_icon="📓")
    logo = """<svg xmlns="http://www.w3.org/2000/svg" width="54" height="54" viewBox="0 0 54 54" aria-hidden="true">
        <rect width="54" height="54" rx="15" fill="#087364"/>
        <g stroke="white" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round">
          <rect x="14" y="11" width="26" height="32" rx="4"/>
          <path d="M11 19h6m-6 8h6m-6 8h6M29 16v8m-4-4 4 4 4-4m-4 18v-8m-4 4 4-4 4 4"/>
        </g>
      </svg>"""
    st.html("""
    <style>
      .stMainBlockContainer {max-width: 46rem; padding-top: clamp(4rem, 7vh, 6rem);}
      .st-key-compressor {border-radius: 14px;}
      [data-testid="stFileUploaderDropzone"] {
        border: 1.5px dashed #84B7AF; padding: 1.5rem 1rem; background: rgba(8,115,100,.07);
      }
      .heading {display:flex; align-items:center; gap:16px; margin-bottom:10px}
      .heading img {flex:none; margin:0;}
      .heading h1 {font-size:clamp(1.5rem,5vw,2.1rem); letter-spacing:-.04em; padding:0; margin:0; line-height:1.2;}
      .heading p {font-size:.96rem; opacity:.85; margin:4px 0 0; line-height:1.45}
    </style>
    <div class="heading">
      <img width="54" height="54" alt="" src="data:image/svg+xml;base64,LOGO_DATA">
      <div><h1>Notebook compressor</h1>
      <p>Reduce the size of image outputs in a Jupyter or Colab notebook.</p></div>
    </div>
    """.replace("LOGO_DATA", base64.b64encode(logo.encode()).decode()))
    st.caption("Uploads are processed on the app server. Remove passwords, API keys and private data first.")
    with st.container(border=True, key="compressor"):
        upload = st.file_uploader("Upload a notebook", type=["ipynb"], max_upload_size=100, on_change=reset)
        col1, col2 = st.columns(2)
        width = col1.selectbox("Max image width", [480, 640, 800, 1024, 1280, 1600, 2048],
                               index=2, format_func=lambda n: f"{n:,} px", on_change=reset)
        fmt = col2.selectbox("Image format", ["JPEG", "PNG"], on_change=reset)
        quality = 80
        if fmt == "JPEG":
            quality = st.slider("JPEG quality", 30, 95, 80, 5, on_change=reset,
                                help="Lower values usually make smaller files. Transparency turns white.")
        else:
            st.caption("PNG keeps transparency and sharp edges. Resizing can still reduce detail.")
        result = st.session_state.get("result")
        if result is None:
            if st.button("Compress notebook", type="primary", icon=":material/compress:",
                         width="stretch", disabled=upload is None):
                try:
                    with st.spinner("Compressing image outputs…"):
                        result = compress_notebook(upload.getvalue(), width, fmt, quality)
                    st.session_state.result = result
                    st.rerun()
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
                    st.error("Couldn't read this notebook. Export it as a version 4 .ipynb file from Jupyter or Colab and try again.")
        else:
            output, changed, kept, skipped = result
            before = upload.size
            after = len(output)
            if changed:
                st.success(f"Compressed {changed} image{'s' if changed != 1 else ''}.")
            elif kept or skipped:
                st.info("No size reduction with these settings. The download is unchanged.")
            else:
                st.info("No PNG or JPEG code outputs found. The download is unchanged.")
            if kept:
                st.caption(f"Images kept at their original size to avoid a larger file — {kept}")
            if skipped:
                st.caption(f"Unsupported, oversized or unreadable image outputs skipped — {skipped}")
            a, b, c = st.columns(3)
            a.metric("Original", size(before))
            b.metric("Download", size(after))
            c.metric("Space saved", f"{100 * (before - after) / before:.1f}%")
            stem = Path(upload.name).stem
            filename = f"{stem}_compressed.ipynb" if changed else f"{stem}_unchanged.ipynb"
            st.download_button("Download notebook", output, file_name=filename,
                               mime="application/x-ipynb+json", type="primary",
                               width="stretch", icon=":material/download:", on_click="ignore")
    st.caption(":material/lock:  Processed in memory. Your notebook code is never run.")


if __name__ == "__main__":
    main()
