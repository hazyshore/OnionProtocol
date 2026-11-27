class KoiLoaderError(Exception):
    """Base exception for OnionKoiLoader."""


class PngParseError(KoiLoaderError):
    pass


class CardParseError(KoiLoaderError):
    pass


class ZipmodParseError(KoiLoaderError):
    pass


class SafeWriteError(KoiLoaderError):
    pass
