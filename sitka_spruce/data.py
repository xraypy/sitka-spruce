import os
import sys

import asteval
import hdf5plugin
import h5py
import sqlite3
import stat

try:
    import zarr
except ImportError:
    zarr = None
try:
    from zarr_sqlite import SQLiteStore
except:
    SQLiteStore - None

import numpy as np
from pathlib import Path

from pyshortcuts import gformat, isotime

from .logger import get_logger

# epics epoch is Jan 1, 1990: offset to Unix Timestamp
EPICS2UNIX_EPOCH = 631152000.0

FILE_OPENERS = {'hdf5': h5py.File, 'h5': h5py.File}
COMMONTYPES = (int, float, complex, str, bytes, bool, list, tuple, np.ndarray)
ARRAY_TYPES = ['ndarray', 'h5py.Dataset']
GROUP_TYPES = ['h5py.Group']
ZARR_OBJS = []
DICT_OBJS =  [dict, h5py.Group]
ARRAY_OBJS = (h5py.Dataset]

if zarr is not None:
    FILE_OPENERS['zarr_filestore'] = zarr.open
    ARRAY_TYPES.append('zarr.Array')
    GROUP_TYPES.append('zarr.Group')
    ZARR_OBJS = [zarr.Array, zarr.Group]
    DICT_OBJS.append(zarr.Group)
    ARRAY_OBJS.append(zarr.Array)

EPICS_NDATTR = 'entry/instrument/NDAttributes'

# reverse map of hdf5plugin filters
HDF_FILTERS_MAP = {v: k for k, v in hdf5plugin.FILTERS.items()}

def is_zarr_sqlite(db: str|Path|sqlite3.Connection) -> bool:
    """test if database file or open connection is a valid zarr_sqlite.SQLStore

    a valid file has tables 'zarr' and 'zarr_sqlitestore_metadaata',
    and the 'zarr_sqlitestore_metadata' table has keys
    'sqlitestore_version' and 'created_by'
    """
    if SQLiteStore is None or zarr is None:
        return False
    zarr_tables = ("zarr", "zarr_sqlitestore_metadata")
    metadata_keys = ("sqlitestore_version", "created_by")

    if isinstance(db, sqlite3.Connection):
        dbconn = db
    else:
        try:
            dbconn  = sqlite3.connect(db)
        except sqlite3.DatabaseError:
            return False

    if not isinstance(dbconn, sqlite3.Connection):
        return False
    cursor = dbconn.cursor()
    try:
        cursor.execute("select name from sqlite_master where type='table';")
    except sqlite3.DatabaseError:
        dbconn.close()
        return False

    tables = [row[0] for row in cursor.fetchall()]
    valid = all([tab in tables for tab in zarr_tables])
    if valid:
        cursor.execute("select k from zarr_sqlitestore_metadata;")
        mkeys = [row[0] for row in cursor.fetchall()]
        valid = all([mkey in mkeys for mkey in metadata_keys])
    dbconn.close()
    return valid

def zarr_sqlite_open(path, mode=None):
    if SQLiteStore is None or zarr is None:
        raise ValueError("Cannot open SQLiteStore with zarr sqlite installed")

    if isinstance(path, str):
        path = Path(path)
    # print("zarr_sqlite_open ", path, path.resolve().as_posix())
    if not is_zarr_sqlite(path.resolve().as_posix()):
        raise ValueError(f"'{path}' is not Zarr SQLiteStore")
    else:
        conn = sqlite3.connect(path)
        cur = conn.cursor()
        cur.execute('update zarr_sqlitestore_metadata set v="" where k="incompatible_flags";')
        cur.execute('update zarr_sqlitestore_metadata set v="" where k="compatible_flags";')
        conn.close()
        if mode is None:
            write_access = path.p.stat().st_mode & (stat.S_IWUSR)
            mode = 'a' if write_access else 'r'

        store = SQLiteStore(path)
        return zarr.open(store=store, mode=mode)


def get_opener(path):
    """get file opener for path name
    currently returns one of h5py.File or zarr.open
    """
    if isinstance(path, str):
        path = Path(path)

    opener = None
    suffix = path.suffix.lower().lstrip('.')
    if suffix in FILE_OPENERS:
        opener = FILE_OPENERS[suffix]
    elif h5py.is_hdf5(path):
        opener = FILE_OPENERS['h5']
    elif is_zarr_sqlite(path):
        opener = zarr_sqlite_open #  (path.exists() and path.is_dir() and   # home-built 'is_zarr'

    elif (path.exists() and path.is_dir() and   # home-built 'is_zarr'
          (path/'zarr.json').exists() and
          (path/'zarr.json').is_file()):
        opener = FILE_OPENERS['zarr_filestore']

    return opener

def get_sitka_files(folder=None, logger=None):
    """get sitka supported files from a foloder"""
    files = {}
    write = logger.info if logger is not None else print
    if folder is not None:
        path = Path(folder)
        if path.exists() and path.is_dir():
            for fname in os.listdir(path):
                thispath = Path(path, fname)
                opener = get_opener(thispath)
                if opener is not None:
                    try:
                        dset = opener(thispath.absolute(), mode='r')
                        files[thispath.name] = dset
                    except Exception:
                        write(f"Warning: could not open {fname} with {opener}")
    return files


def cast_int(val):
    return str(int(val))

def cast_complex(val):
    try:
        out = f'{gformat(val.real)}+{gformat(val.imag)}j'
    except Exception:
        out = f'{val.real}+{val.imag}j'
    return out

def cast_float(val):
    try:
        out = gformat(val)
    except Exception:
        out = f'{val}'
    return out

def cast_bytes(val):
    if isinstance(val, bytes):
        try:
            v = val.decode('utf-8')
        except ValueError:
            v = str(val)
    else:
        v = str(val)
    return v

def dtype2str(dtype):
    """return string casting type for datatype"""
    cast = cast_bytes
    if dtype in (bool, int, np.byte, np.bool, np.uint16, np.uint32,
                 np.uint64, np.int16, np.int32, np.int64):
        cast = cast_int
    elif dtype in (np.complex64, np.complex128):
        cast = cast_complex
    elif dtype in (np.float64, np.float32, np.float16):
        cast = cast_float
    return cast

def get_items(obj):
    """return whether object is dict-like for tree"""
    if isinstance(obj, DICT_OBJS):
        return {key: obj[key] for key in obj}
    elif isinstance(obj, ARRAY_OBJS):
        return obj


def array2isotimes(arr, timespec='microseconds', is_epics=False):
    """convert ndarray of timestamps to list of isotime strings

    Arguments
    ---------
    arr        ndarray of timestampls
    timespec   str, 'seconds', 'milliseconds', or 'microseconds'
    is_epic    bool if timestamps are using the Epics epoch [False]
    """
    offset =  EPICS2UNIX_EPOCH if is_epics else 0.0
    return [isotime(offset+x, timespec=timespec, sep=' ') for x in arr]

def get_itemtype(obj):
    """return 'itemtyp for object,

    is dict-like for tree

    """
    itemtype = None
    if isinstance(obj, dict):
        itemtype = 'dict'
    elif isinstance(obj, h5py.Group):
        itemtype = 'h5py.Group'
    elif isinstance(obj, h5py.Dataset):
        itemtype = 'h5py.Dataset'
    elif zarr is not None and isinstance(obj, zarr.Group):
        itemtype = 'zarr.Group'
    elif zarr is not None isinstance(obj, zarr.Array):
        itemtype = 'zarr.Array'
    else:
        itemtype = obj.__class__.__name__
    return itemtype

def get_hdf5_compression_info(obj):
    """get a dict of compression information for a dataset"""
    out = {}
    if obj.compression is not None:
        if obj.compression == 'unknown':  # try to use hdf5plugin to get compression

            plist = obj.id.get_create_plist()
            filters = [plist.get_filter(i) for i in range(plist.get_nfilters())]
            comps, opts = [], []
            for filtid, _, fopts, labbytes in filters:
                try:
                    label = labbytes.decode('utf-8').split(';')[0]
                except Exception:
                    label = None
                if label is None and filtid in HDF_FILTERS_MAP:
                    label = HDF_FILTERS_MAP[filtid]
                comps.append(label)
                opts.append(repr(fopts))

            if len(comps) == 0:
                comps = ['unknown']
            out['compression'] = ', '.join(comps)
            out['compression_opts'] = ', '.join(opts)

        else:
            out['compression'] = str(obj.compression)
            if obj.compression_opts is not None:
                out['compression_opts'] = str(obj.compression_opts)
    return out

def get_attributes(obj, itemname, itemtype):
    """get attributes for hdf5 Groups/Datasets"""
    out = {}
    nodes = [itemname]
    if '/' in itemname:
        nodes = itemname.split('/')
    node = nodes.pop()
    parent = '/'.join(nodes)
    if len(nodes) > 0:
        out['parent'] = parent
    if len(node) > 0:
        out['node'] = node
    out['datatype'] = itemtype

    if isinstance(obj, (h5py.Group, h5py.Dataset)):
        if isinstance(obj, h5py.Group):
            out['# members'] = str(len(obj.keys()))
        elif isinstance(obj, h5py.Dataset):
            if obj.shape == (1, ):
                out['value'] = dtype2str(obj.dtype)(obj[0])
            out['dtype'] = str(obj.dtype)
            out['shape'] = str(obj.shape)
            out['chunks'] = str(obj.chunks)
            out.update(get_hdf5_compression_info(obj))

        if len(obj.attrs) > 0:
            out['_attributes_'] = 'object attibutes'
            for key, val in obj.attrs.items():
                out[key] = str(val)
    elif zarr is not None and isinstance(obj, ZARR_OBJS):
        if isinstance(obj, zarr.Group):
            out['storage'] = obj.store.__class__.__name__
            out['# members'] = str(obj.nmembers())
        else:
            if obj.shape == (1, ):
                out['value'] = dtype2str(obj.dtype)(obj[0])
            out['dtype'] = str(obj.dtype)
            out['shape'] = str(obj.shape)
            out['chunks'] = str(obj.chunks)
            out['nbytes'] = str(obj.nbytes)
            for comp in obj.compressors:
                out['compressor'] = comp.__class__.__name__
                for cattr in ('cname', 'clevel', 'shuffle', 'blocksize', 'level'):
                    aval =  getattr(comp, cattr, None)
                    if aval is not None:
                        out[cattr] = str(aval)

        if len(obj.attrs) > 0:
            out['_attributes_'] = 'object attibutes'
            for key, val in obj.attrs.items():
                out[key] = str(val)

    return out



def datasize_repr(obj):
    """return string-representation of data size"""
    if isinstance(obj, (h5py.Dataset, np.ndarray)):
        nbytes = obj.nbytes
    else:
        nbytes = sys.getsizeof(obj)

    dsize = f'{(nbytes/1024.0):.1f}KB'
    if nbytes > 9.5e8:
        dsize = f'{(nbytes/1073741824.0):.1f}GB'
    elif nbytes > 9.5e5:
        dsize = f'{(nbytes/1048576.0):.1f}MB'
    return dsize

def dim_repr(reductions):
    """return representation of dimension reductions"""
    reps = []
    for idim, use, method, imin, imax in reductions:
        rep = ':'
        if use:
            rep = f'{imin}' if method == 'single' else f'{method}({imin},{imax})'
        reps.append(rep)
    return f"[{','.join(reps)}]"

def dim_code(reductions):
    """return Python code representation of dimension reductions"""
    reps = []
    sums = []
    saxis = []
    off = 0
    npts = 1.0
    use_mean = False
    for idim, use, method, imin, imax in reductions:
        if not use:
            reps.append(':')
        elif method == 'single':
            reps.append(f'{imin}')
        else:
            reps.append(f'{imin}:{imax}')
            saxis.append(idim)
            sums.append(f'sum(axis={idim-off})')
            off += 1
            if method == 'mean':
                npts *= max(1, imax-imin)
                use_mean = True
    words = [f"[{','.join(reps)}]"]
    if len(saxis) == 1:
        words.append(f'sum(axis={saxis[0]})')
    elif len(saxis) > 1:
        words.append(f'sum(axis={tuple(saxis)})')
    out = '.'.join(words)
    if use_mean or npts > 1.0:
        out = f'{out}/{int(npts)}'
    return out

def get_data(obj, reductions):
    """return dataset (1d or 2d) from multidimensional array"""
    slices = []
    sumaxis = []
    npts = 1.0
    ndims = len(obj.shape)
    for idim, use, method, imin, imax in reductions[:ndims]:
        if use:
            if method == 'single':
                imax = imin + 1
            else:
                sumaxis.append(idim)
                if method == 'mean':
                    nx = max(1, imax-imin)
                    npts = npts*nx
            slices.append(slice(imin, imax))

        else:
            slices.append(slice(None, None))
    ret = obj[tuple(slices)]
    if len(sumaxis):
        ret = ret.sum(axis=tuple(sumaxis))/npts
    return ret.squeeze()

class SitkaData:
    """
    Sitka Datasets and evaluation with asteval

    Attributes
    -----------
    datasets     dict for hdf5/zarr objects
    arrays       dict of working arrays taken from datasets or saved by user
    arrayshapes  dict of arrayshapes to list of named arrays.


    Methods
    -----------
    add_dataset   add dataset by name
    add_array     add an array by name
    eval          evaluate an expreesion or block of code with arrays/datasets
    """
    def __init__(self, logger=None):
        self.datasets = {}
        self.arrays  = {}
        self.array_addrs  = {}
        self.array_shapes = {0: []}
        self.logger  = get_logger() if logger is None else logger
        self._asteval = asteval.Interpreter(with_numpy=True,
                                with_import=True, with_importfrom=True)
        self._asteval.symtable['datasets'] = self.datasets
        self._last_error = None

    def add_dataset(self, name, dataset):
        self.datasets[name] = dataset

    def add_array(self, name, data, address=None):
        """add array to interpreter, and keep track of its shape"""
        dshape = 0
        if isinstance(data, np.ndarray):
            dshape = data.shape

        self.logger.info(f"Add array {name=} {address=} {dshape=}")
        # remove existing value
        if name in self.arrays:
            oldval = self.arrays.pop(name)
            oshape = 0
            if isinstance(oldval, np.ndarray):
                oshape = oldval.shape
            if name in self.array_shapes[oshape]:
                self.array_shapes[oshape].remove(name)

        # add new data array
        if dshape not in self.array_shapes:
            self.array_shapes[dshape] = []
        self.array_shapes[dshape].append(name)
        self.arrays[name] = data
        self._asteval.symtable.update(self.arrays)
        if address is not None:
            self.array_addrs[name] = address

    def eval(self, str):
        out = self._asteval(str)
        if len(self._asteval.error) > 0:
            self.logger.warning(f"error evaluating expression '{str}'")
            self._last_error = [e for e in self._asteval.error]
            return None
        else:
            return out

    def export_hdf5(self, path, arraynames):
        """write HDF5 file with values for named arrays"""
        f = h5py.File(path, 'a')
        root = f.create_group('sitka_arrays')
        root.attrs['saved_date'] = isotime()
        for name in arraynames:
            dat = self.arrays.get(name, None)
            if dat is None:
                continue
            shape = dat.shape
            dset = root.create_dataset(name,  data=dat,
                                       compression='gzip',
                                       compression_opts=2,
                                       chunks=shape)
            dset.attrs['origin'] = self.array_addrs.get(name, 'unknown')
        f.close()
