"""Optional, read-only local SC2 icons. No installer, external tools or network access."""

import os
import struct
from hashlib import sha256
from pathlib import Path

from ..sc2_icons import decode
from ..timeline import trim

# Liberty.SC2Mod/Base.SC2Assets, icons in build 98745. Only the local
# CASC index prefixes and SHA-256 checksums of the encoded records are pinned.
# Unknown formats, missing files or different bytes use the built-in artwork.
PINS = {
    "Adept": "eef4ee2ac3d6b8b3ed 49aa5ec13e88603e13ede86ac3a21f38bd8b6aa93f4c28e875df80deff94471e",
    "Adrenal Glands": "8b5e67787e59de5d47 01909184d4915a8d675e9f46899669d682f17c1e33f316625c961b30b9cdc8b9",
    "Archon": "c1a5f5d0909d259d72 f4cb1af3da9b9b9b7d103eefef06a2e62ed932bdcc1a56943329c93de8f626bc",
    "Assimilator": "d6cb6ca769e6628231 5d7d31bbf0658df9c05cf8b1538ed5a1a87430e3faa44b117875bb5405d0acbb",
    "Auto-Turret": "f01f9724134fff084f f9bcc48e686f519dcf65bbea7952885db625cbbda7129cb5323cd481b77eb96f",
    "Baneling": "94e29553be741169f0 a248a6a1825fdfc07e1444da192f4b4771d82c59af2df6a7d859f2943db5a466",
    "Baneling Nest": "b80a084733b857b9fd 496fc26857c9d5b3d51d444ce44083bbdd6d795ca168cd474028b46cb08c5c82",
    "Blink": "f3a304c327959bfced 2a78ac32648de062c25ca201d9de2c044454491d53bbc97f530dd334a15f33fd",
    "Brood Lord": "1b895bf03b7fffa8d5 6ff0e85d0caefbef7a98d1cc0b95f3c1b559380c9148cb190275cbeacc0f8365",
    "Broodling": "2123671f4cc37e0822 d02a1aba23a1bc65e90a08458a4b9ad6ed5d9ef72120a004bd320f4e327acfc2",
    "Burrow": "e9a7d0ec2d43ff89d7 17396a1310cbe38ecbc90b1a0e690a473d2d91248f99ecba8c0e6454769b714e",
    "Carrier": "1b9b945f2f530d600d 6ca471beebb1fffe1dc22e6549ff67b328a4abf22d6a4e20d18ed5c84db05d0b",
    "Centrifugal Hooks": "4c24cad1fda2134db2 e44ddd49b127a4f9214a5c80df3dd835ac59206ac7520688ea36098c9353972f",
    "Changeling": "2548ae94dad93479c6 88e9c1174e17691a76c77ddd7700c2e7a8b51743cf5a57e0498bd4886e73cd07",
    "Charge": "6c8faa5f4f83ba9462 3ec33112f7539d7e382ea4fb993b0efbe754e76cd82810b941808c6f97484343",
    "Chitinous Plating": "1b14a54a2585d47464 760544cf5e0e267ee713fc3148fd26d6d9184ff9bd870386334f683b710f05f0",
    "Colossus": "0000be6f494da79dfa 3db28b42928d91a7f4fe5641e9bbcc67f4196105b620e35e27adbd13dee54180",
    "Corruptor": "c950f1350dd22e19ff 3d405b0d619dc8cbfb976dd7c313f52eac32b8ee05baa4373b13059c58a9cb8c",
    "Creep Tumor": "daecd94944a4040d7f 9f71e63c953701d64eb691882c9bc59cb34ab682f3d3336bc7100a3cda5099b6",
    "Cybernetics Core": "45bbbac11151588389 da63be3e5410de190e980f1822824fc2b63cf8673a8a17bb9a87be5f630cb613",
    "Dark Shrine": "960a9c55d1af31ab5c 7704fbd66f4db522d0b97d91ec130ee01230a4fd12623e91f43ec4bdc9078679",
    "Dark Templar": "54411327065736988c b5dda63836d2cd657fbe952e60404546f976498c94347a60911d051f23864800",
    "Disruptor": "9b40f079d0392e7cdb 7c10fc374c57d3ccce43eff4f067b458200c81bc2d5b1259c01e3108e282e941",
    "Drone": "e9815c2eef707f87b9 2fb8ca51aad55e1d1d34d6532c37e16c2b89de03518015c961b1e15f341710a7",
    "Evolution Chamber": "3ce9719c58ec4c26fb 228427a37e58b206daf2b2fea8421700c3167528722c8191e73d2da6ca9d0048",
    "Extended Thermal Lance": "ea610427e49a50d838 ce40f378774b2500f92b77859a940d01f7f88faaa3f2f29764ff29a8de3fd324",
    "Extractor": "3070ebed70b1ec2191 11a73e7b3d37fbd0034dcbcdf4ed81dfc23aa1b73e374c5f1b98ca8cb05d04b5",
    "Fleet Beacon": "e90298e082318c5deb 1119c437b02700a57e81485380362ccd38bbf3740c6324387b6069fd6c9e7059",
    "Flux Vanes": "c5974bfc37e9f70283 5040b6ffb511f5e8327b7fc2cb50df3e5d27040580313c3d69ce0eca42e944d9",
    "Forge": "03bd25dca6f109f8b1 5329f48a98edd47e01ade6ad476a2711c566d323ae7f5ae176d4a7a20b749238",
    "Gateway": "351480a5ea00fd0b94 5ee3605e5353c50c926a0a8e62d1b724c0d7eb2a4fd06c8eda654d5487d31825",
    "Glial Reconstitution": "f0cbfb2bdb99b30725 96b7a845e953d68c025a8cce5202a2d02902cd39236e6aa388a5c4d72a0e39e8",
    "Gravitic Drive": "3e2aca430cdb842736 3aeefa9e1c6346ffe77c1d6db08be8e2e5c8ec88ea7391173504350d581902d2",
    "Greater Spire": "ded01439b10712e6e9 3216c74695e7af42d7a3af3e972317935f0420b0727c6f1f18aed347f1604066",
    "Grooved Spines": "d6a840d556ea5573c0 8581d0afaed2af45ba2a6624f7cbe921cc4f04eefeae3caf6dde52cb7d934530",
    "Hatchery": "f5a6b0044621c61f28 f33b18ec191575b264e3b5fddfa6fe1dddaea336195ca1da0d6683bb3dbe898c",
    "High Templar": "5d99fb3fbdf7bad25e ab2c753a8a928731332dba3d78a6ef8bfbe7e0f93788429a04396565e33bf18f",
    "Hurricane Thrusters": "a09a6cd4f293781252 d5db54cde426d5a7ecf7000efae8dc7f42a1f58f29b82820cce0d984de2cf377",
    "Hive": "1431a6549a6f47727d 31769b420709b6b6862f55344584b99bf33cbd5474b028ed91a5daa67da11bab",
    "Hydralisk": "b7993e2e9692d1d5f0 fe472e9e89023a361db00cdb89266162b909b39e5e96d5e06b9c2d13ec94cf1a",
    "Hydralisk Den": "d5935216480c73c7da 377e8496942fb787123eaaa053d19002b89cf7c347c213636b55006ee240f4fe",
    "Hyperflight Rotors": "b253310e8c3a4caeaf 0dd1496dd883e9ff050c3290768a0a0f027a96366db4faf824d846f1ef6d92e5",
    "Immortal": "4226e1b4d735ad5e2b d611b5d545db5ed650bb111e8fd4a9b179848d267a30a5827c6fced6343cd02e",
    "Infestation Pit": "c106aa2990d4eaebd4 c42b1b2e252785d0f8ced821ce41e72a8e57a2a7b5ffc94314272446598827ad",
    "Infested Terran": "42ab71a96b06c33764 6905ca4657dbbdda3a504e592cdef6645b19cc08f407747ae9bfdbc6e3551be2",
    "Infestor": "3931730539bb4763b1 736fc8c5e41829623bdbae28add736a3260f044bdc071886058e031aa1685e3f",
    "Interceptor": "d83df61ef7f73ccc2d 06c52f1cfce640705cb1aa88bdfc05d384da26908236184a7834909882ab8b35",
    "Lair": "41abaa404ff25e1916 31be402d134f2f3f74bcd1d29e11dee166b39cc33981a91c0797fe65e32b67f5",
    "Locust": "0be26a0f6e49c4cbfa dbec364c372cbcc7d7163743d17a24152b6f57e27511a86fcbed8bbd67cf415d",
    "Lurker": "1dabde9de6542a2015 86045ebd2b0f793d0b745ac307a4d0a9dbb55c527bc466b21446107c925cf9b3",
    "Lurker Den": "db49cb0da47ed9f7ce 6323309f8c6c947a3aff336d1639d9462a260e855e33f1045ddcdc918315c708",
    "Mag-Field Accelerator": "198db2cdb4e540a4cf 8fe825553136f625ffd2910c1a0c42b596dc63c737af6a013a069db4c704bcc4",
    "Metabolic Boost": "bc53abc5be99ba9fb3 e90b5ac6f3ed6fd4d2cb612c8569a03f22f33223855b9b24045a4e32307bfe8d",
    "Mothership": "eb0185b7218b6ebf7c ea24885d076df8a5ebbf3b65611770a7b2a2a9438391bd94e1c6d2434fc88ccc",
    "Mothership Core": "2dbd56c9e662cf7c9f bb1ef12a3bcff5f031bee35f9a5b5360eaa4b9647279bd0614780cda2a14675b",
    "Muscular Augments": "1cebdac3d7c9b2e653 2752053812cfbce679531b3d7f06a12f59b7208a8583af4c8f45010017333a9c",
    "Mutalisk": "c141103b3569cd37db 2377b9ef62c04838a138df7a84a0c418502e049de26be095c8603366a6fb3c07",
    "Nexus": "31fd127d93518cd479 c03c9a8eeb98a61bc50802619b26adbf4e6833656c3f3a628af4eec3cb38325a",
    "Nydus Network": "d0d5327a6badfcefd6 6fc103658ee219e8fa9f3bd689359667319b590b9d11b6c68175edfb55b5d299",
    "Nydus Worm": "35bda1b1f9ff759e9f b09cd937ef74a31f2dde37f917fd174cd621ed3c83b3916ee7b1b62886636e25",
    "Observer": "1919b452693b5edd67 bb5009ee8a57d7ba3b2446f09e9ecbe473727d8c10cf4daf2dc92ae145680e37",
    "Oracle": "1ebb288aef44040e56 86e5ff1681872ebf901315fc13b9dc42c2a7a003329008690555fdacd23921e6",
    "Overlord": "b161208ffaba0d9596 bf82536b93a8403cf0be9754be84b4dff16831c2087727d3f40d8c7453f3caf1",
    "Overseer": "67d3a3c87a9a60da75 dd2271110a9d11c1356903f892e31fc72c11a2d33d8f6aeeac41ecd7200a428d",
    "Phoenix": "b4bab81d2caa490e10 677dbe0884c3b94e55637e2a909dbb719dc6ed12a254317afb2e73a45966bb31",
    "Photon Cannon": "1d882acd8fe37f7845 68e70e5e502a4c5c351e16b38253a6aa6afaa22087bd885073f6d1b1f873a77f",
    "Pneumatized Carapace": "0341cc829b5ba3eef5 dbff8eacaad72ff893bd258e40db1955ff0cd72ba0d268a5230b8b1b6dd80d14",
    "Probe": "6c9b8b78151f447d98 d03f1751b8ee61109106c4aacfea9b80e34e6fe839c7f1e8889b35c952717b07",
    "Protoss Air Armor Level 1": "c6b2c9310a65665716 b830bdca2d7d4790382f8580efc032c4fbfa10efb0c2dd2b2c37670c10cb0289",
    "Protoss Air Armor Level 2": "3558f4b1189c222778 ee921169444c43c146108aa472a98a4d2261f4c1e61b06f5f7b9026eeafff662",
    "Protoss Air Weapons Level 1": "3972bffdc8da291810 362689c0b559070514d598b8b54575ee4477e3abda84985c3f766488106d89fe",
    "Protoss Air Weapons Level 2": "7a4171255146e08cb5 560fb934e62ba9683872025811616d0494fe1ccdd7f706a4d6fd1f5825860704",
    "Protoss Ground Armor Level 1": "0ab80de94c6d32f278 856ebf736642814667bb6f9e21980330c21a64b5909ed3ac8b98e897df658b89",
    "Protoss Ground Armor Level 2": "86e972dabd74e55115 80ad2c269b782ddd3a6bf0092ed6ac92f43d6548ad90e2a99b4f60d1e69b14aa",
    "Protoss Ground Weapons Level 1": "64ce48d52dcf3138b9 c68a5172c7d8be7453f630a188e21d630317f4fbd7147dd8a484ffc1188648f2",
    "Protoss Ground Weapons Level 2": "2ef7832fa929965bce 031f8b09536cc76abdbca1f67ecf67ae485a5fb774d6c1e213d42391bf0cfc48",
    "Protoss Shields Level 1": "cb5d4117c565a7bfce 9f1e6b9841da49e6c4e9a6bb35b8f77d00bd61bbbc88c835a65ab11d0e8e0562",
    "Protoss Shields Level 2": "c278e2bd9086c8280e 9c37ecf2d560bfed9ed3f3e7526618ad09fe5f6e78f0c578c7b48d5417f5b274",
    "Psionic Storm": "051b15f3f19d1797cc 9dad0bfdd2a1cec5f1881683ca1a1ccd9cedc002c7501db80dfbf9ce51340ad8",
    "Pylon": "635bae22e44fd395c0 32438cc10015404c4f0a09b82d40c50e1cee6c6a43dbc676a62ae5ee92416303",
    "Queen": "7447507ec8acc6edad 0f39ae1ebdeaf8c0f8e681aa8943d74227cbd0e92f4756bbb54ea1d36b6b72e0",
    "Ravager": "38c40484431e3ed750 520365e78384ece60f1f9546ad9e66ecbc7be7c79097c910f98b81d06ba7fa48",
    "Resonating Glaives": "770a6827d2a82c4afc 735307b5841f9235934d02e0f18990e10e02e953e6740f02bbaf65d10fb8d469",
    "Roach": "8cb378c93884967ff3 41adf23087b5aa1692ff0bcb134830abf46ab5423a2cca6e2fd75bec0074ddf0",
    "Roach Warren": "ec16a2c9c685ddcbd9 82a90fb46a15be190a3cdc4f92f28c9a4a6efce853d68019790e5e030f2afaa1",
    "Robotics Bay": "09723ed63bd0e1bc66 c3a03f13a05085dec768539ae5750d236a0306b645802fe5c98e15a05e549ea1",
    "Robotics Facility": "209cc1099bbf9e9dc5 00d02155740729266b767ab6eb1106f6330a9f3634397dbbbdb1537a19b3f8de",
    "Sentry": "7939819073a99964b9 b4c2fab88ef9f8582a9758f2976b66890c7f54d6cf83a92f540ac7302eebf250",
    "Shadow Stride": "0fad1186a8c7eaff65 d92a71683e6494889732e12f41c1afd266d4e0d52cd92def9eb50800d9da4182",
    "Shield Battery": "55238b70078d561e07 855133393cd36d89eb82737367cb68045b94958ffcaf8859dc527c740675ba7e",
    "Spawning Pool": "929dd3cca8b3825a99 b63df68ae64d00f01fcd150a064477598465ca8b36cbf4fa48ff0b1195fc2a36",
    "Spine Crawler": "6755de67131a617472 2edae1d1e0e8381516c8fa02dd1ab5c37c3fe03ca04d6e990aaa1424ba75fadf",
    "Spire": "97a8359842ae1ec349 f68f9c2dd83f6745474278ee936a61ff9656e105dfbc19a21fa658bfe1f958c1",
    "Spore Crawler": "04ab4598d8fdb59c13 479d2b0b566fcff4b342ff13942554be8d6e8147a006a8b767d142f62badf5a3",
    "Stalker": "80fccc736b9dc3856f 1ce7df6e0770bc9291afd1972156dd8099677ab78a729771a437124e8a94bcda",
    "Stargate": "3459ceda5ce1cc94f5 a759f9a0c8f9de7dfb46c009ad6229cb3de63c77fd0a372690e4e5183fd5e957",
    "Stasis Ward": "948f49b7b31006e98a e05600bcf49bf2afe6a479d049b226f766ce25a0266a3ae5b5d411bbef36dbf1",
    "Swarm Host": "3d18fd0c0c9354cecd 8a58e5d0ef1c03c28cf801d8bad4a74ce6697073f3f9eb2b1f0a93e28878133f",
    "Tectonic Destabilizers": "ce7c762996c9474fb1 711f4a1501ef6ae9abc2c48baaa3406698b67b285a94f0e024dd8d2ca0483054",
    "Tempest": "5df8c24d80bf3c803f fe64673fcad5b87cf4783b9589eeff7949f0b8b598f4c5f92598ca0898f56da0",
    "Templar Archives": "7127816714d26a152b 7749faf673b74c4788fbfc86d1f0a0c7d84e04e45255a8880b04d12511e450cb",
    "Transport Overlord": "dad158828725c29e00 d2a12e85376ac21925eac47be4f72bdbff9659dbebd8383e219415147e46fb03",
    "Tunneling Claws": "6db727ada0e0ee7817 7585a849229006dbc5c0a84bbdf8ce7eab197a16c93b92966c530d4b93298577",
    "Twilight Council": "85597bf65c216c8b40 329dea8c1312bb4b40d26888b24fab76d4e4b20d1a3f4123c9204661c0802dd1",
    "Ultralisk": "9f41595d3b4719d2be 6b5a987b53170ad135ec808df31b4d2be8b32cc41dff03613e570c7c43295adf",
    "Ultralisk Cavern": "3e7bf0d336cf364716 4f3f94333633e350837cb107a7a1df5391702195f479caae422174875b16b0d5",
    "Viper": "f974a4d44d40d3478f c81ead6502ee40aefbec30f6f0619a4a7856341adafa2bd88f56a505916938a5",
    "Void Ray": "bf02f6b4e7f6b37310 d41e156c3b4e91397f01bdbd744a3d21b71bc8393708f96cb3f3106fd6cbc139",
    "Warp Gate": "59ade81d3cd11a18c5 1ec07459c4470a982fda267d8735a8e614f09da8f1dae0b7033bb371a0bc4176",
    "Warp Prism": "c79ae2c6464974e5ea c5b7b9d7794010d521392f3b71f6214edebe839a3f4e286b76324b675a63e834",
    "Zealot": "91bf8a6b94b8722862 3f0f860d0a7a70f6657ca75d8386b24248d9f51a505d21a9ca6d2610938852eb",
    "Zerg Flyer Armor Level 1": "2d9ce62b9b4ecf6dd8 77a9bd6f57dc5fbdb94ac8840d602061b3307ebbecf9196d55664f0204948b3c",
    "Zerg Flyer Armor Level 2": "eb499ca9c0bf8f8c79 b0573b31f9b4bdf9f9b59bfc1b52ee2a3ba5e17d3a80f907ae7048c6680dbbd9",
    "Zerg Flyer Weapons Level 1": "8da1ca9c9c136bfbb8 2a6bb164c55d206c1c3a308fa702f6fbb7045d690ddc1bfa5a183d08f9d78b20",
    "Zerg Flyer Weapons Level 2": "7bef66fd6616332f39 d1b561fcc7266f958ecc94b5121b9b535d4cd8e48710019c361dcdff09fb5d5c",
    "Zerg Ground Armor Level 1": "d9e813365b09d3f630 1289e0c69950050e9ebe44a14f1f7760163bd093204e44a12c42246714749c5b",
    "Zerg Ground Armor Level 2": "a62803f07176d9af12 25fc28d4ca5b0977e55ea19e450914f536d2f3928db3d9a4d4acbfa886f0364b",
    "Zerg Melee Weapons Level 1": "fff390658b20b3e02d e1349c41e3122189b42e809ed1246db6b57940df7a596aa64d7ac14d133535f6",
    "Zerg Melee Weapons Level 2": "25e3fac47fa5337335 86ada34d5c81883f44d524e017b56096632f84d0614bd074b21feeb6606df5e1",
    "Zerg Missile Weapons Level 1": "3cd17390bd77ab52f6 8866c75afe7b537d710e884ab6ba6ae77f280fa513037f97eb62c1dd8e440c03",
    "Zerg Missile Weapons Level 2": "060fb94cbf7022fab3 6d6175fd961d40003054ecb121395aa8d3297ddc8ebba873615dcefe85a04dfd",
    "Zergling": "1f0784b2326fe24132 edb8c1b898eb3abe6f08d9bb1fc07f4926a3b7dca777f94f442172ace0f6a403",
}
ENTRY = struct.Struct("<9s5sI")


def installation():
    base = os.environ.get("ProgramFiles(x86)")
    if base:
        return Path(base) / "StarCraft II" / "SC2Data" / "data"
    return None


def records(path):
    # Local index v7, little-endian sizes and a big-endian location. The high
    # bits of the location identify data.NNN, the low 30 bits give the offset.
    with path.open("rb") as stream:
        header = stream.read(40)
        size = int.from_bytes(header[32:36], "little")
        if (
            len(header) != 40
            or header[8:10] != b"\x07\0"
            or header[12:16] != bytes((4, 5, 9, 30))
            or size > 4_000_000
            or size % ENTRY.size
        ):
            return
        body = stream.read(size)
        if len(body) == size:
            yield from ENTRY.iter_unpack(body)


def read_icons(folder, cancelled):
    """Run on a worker. Only hash-matched, bounded icon records reach the decoder."""
    images = {}
    if not folder or not folder.is_dir():
        return images
    wanted = {bytes.fromhex(pin[:18]): (name, pin[19:]) for name, pin in PINS.items()}
    for index in sorted(folder.glob("*.idx")):
        if cancelled() or not wanted:
            break
        try:
            for prefix, address, size in records(index):
                if prefix not in wanted:
                    continue
                name, digest = wanted[prefix]
                # This single 256px texture is larger than the normal 76px records.
                large = name == "Tectonic Destabilizers" and size == 140_289
                if not large and not 38 < size <= 30_000:
                    continue
                if cancelled():
                    return images
                position = int.from_bytes(address, "big")
                archive = folder / f"data.{position >> 30:03}"
                with archive.open("rb") as stream:
                    stream.seek((position & 0x3FFFFFFF) + 30)
                    data = stream.read(size - 30)
                if sha256(data).hexdigest() == digest:
                    image = trim(decode(data))
                    if not image.isNull():
                        images[name] = image
                    del wanted[prefix]
        except OSError:
            continue
    return images
