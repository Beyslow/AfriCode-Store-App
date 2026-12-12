from urllib.parse import urlparse
import requests
import re

USER_AGENT = "AfricodeStore/1.0 (abdallahbeyslow6@gmail.com)"
SEARCH_URL = "https://search.openfoodfacts.org/search"      # was: world.openfoodfacts.org/cgi/search.pl
IMAGE_HOSTS = {"images.openfoodfacts.org", "static.openfoodfacts.org"}
MAX_BYTES = 5 * 1024 * 1024




def _first(value):
    """Brands can arrive as a list or as 'A, B': keep just the first one."""
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").split(",")[0].strip()


def search_pictures(name, limit=4):
    """Returns a list of {label, thumb, image}. None means the search itself failed."""
    try:
        response = requests.get(
            SEARCH_URL,
            params={"q": name, "page_size": 12,
                    "fields": "code,product_name,brands,image_front_url,image_front_small_url"},
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 12),
        )
        response.raise_for_status()
        hits = response.json().get("hits", [])
    except (requests.RequestException, ValueError) as error:
        return None

    results = []
    for hit in hits:
        image = hit.get("image_front_url")
        thumb = image
        if not image or urlparse(image).hostname not in IMAGE_HOSTS:
            continue                                    # skip products with no usable picture
        label = " ".join(x for x in (_first(hit.get("brands")), str(hit.get("product_name") or "")) if x)
        results.append({"label": label or name, "thumb": thumb, "image": image})
        if len(results) == limit:
            break
    return results


def download_picture(url):
    """Download one picture, but only from Open Food Facts."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in IMAGE_HOSTS:
        raise ValueError("That picture address isn't allowed.")

    data = b""
    with requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8,
                      stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                raise ValueError("That picture is too large.")
    return data

def download_best(url):
    """Try the original-size copy first (front_en.3.400.jpg becomes front_en.3.full.jpg),
    and fall back to the size we were given if it isn't there or is too big."""
    full = re.sub(r"\.(100|200|400)\.jpg$", ".full.jpg", url)
    if full != url:
        try:
            return download_picture(full)
        except (ValueError, requests.RequestException):
            pass                                     # no full copy, or over 5 MB: use the normal one
    return download_picture(url)