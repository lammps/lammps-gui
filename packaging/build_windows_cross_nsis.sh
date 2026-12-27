#!/bin/bash

APP_NAME=lammps-gui
DESTDIR=${PWD}/LAMMPS_GUI
SYSROOT="$1"
VERSION="$2"
SRCDIR="$3"

# always start from an empty staging area. DLLs left over from a previous build may be from
# a different version than what we compile with now and then the installed program won't start
echo "Delete old files, if they exist"
rm -rf "${DESTDIR}" "LAMMPS-GUI-Win10-x86_64-v${VERSION}.exe"

echo "Create staging area for deployment and populate"
DESTDIR=${DESTDIR} cmake --install .  --prefix "/" || exit 1

# no static libs needed
rm -rvf ${DESTDIR}/lib ${DESTDIR}/bin/liblammps.dll
# download a precompiled LAMMPS library dll
curl -f -L -o liblammps.dll https://download.lammps.org/lammps-gui/liblammps.dll || exit 1
mv -v liblammps.dll ${DESTDIR}/bin/
# download ffmpeg and gzip
curl -f -L -o ffmpeg-win64.exe.gz https://download.lammps.org/thirdparty/ffmpeg-win64.exe.gz || exit 1
gunzip -f ffmpeg-win64.exe.gz || exit 1
mv ffmpeg-win64.exe ${DESTDIR}/bin/ffmpeg.exe
${SRCDIR}/packaging/sign.sh ${DESTDIR}/bin/ffmpeg.exe || exit 1
curl -f -L -o gzip.exe.gz https://download.lammps.org/thirdparty/gzip.exe.gz || exit 1
gunzip -f gzip.exe.gz || exit 1
mv gzip.exe ${DESTDIR}/bin/
${SRCDIR}/packaging/sign.sh ${DESTDIR}/bin/gzip.exe || exit 1
for dll in libintl-8.dll libpcre2-8-0.dll
do \
    cp -v ${SYSROOT}/bin/${dll} ${DESTDIR}/bin
done

skipdlls="msvcrt ADVAPI32 CFGMGR32 GDI32 KERNEL32 MPR NETAPI32 PSAPI SHELL32 USER32 USERENV UxTheme VERSION WS2_32 WSOCK32 d3d11 dwmapi liblammps msvcrt_ole32 dxgi IMM32 ole32 OLEAUT32 WINMM WTSAPI32 COMCTL32 PSAPI bcrypt CRYPT32 IPHLPAPI Secur32 api-ms-win-core-path-l1-1-0 WLDAP32 api-ms-win-core-synch-l1-2-0 AUTHZ d3d12 DWrite ntdll api-ms-win-core-winrt-l1-1-0 api-ms-win-core-winrt-string-l1-1-0 comdlg32 d2d1 d3d9 SETUPAPI SHCORE SHLWAPI DNSAPI WINHTTP ncrypt mscms"

echo "Copy required Qt plugins"
mkdir -p ${DESTDIR}/qt6plugins
for plugin in iconengines imageformats platforms styles tls
do \
    cp -r ${SYSROOT}/lib/qt6/plugins/${plugin} ${DESTDIR}/qt6plugins/ || exit 1
done

# the copied DLLs may need more DLLs, so repeat until there is nothing left to copy
echo "Copying required DLL files"
copied=1
while test ${copied} -gt 0
do \
    copied=0
    for dll in $(objdump -p ${DESTDIR}/bin/${APP_NAME}.exe ${DESTDIR}/bin/*.dll ${DESTDIR}/qt6plugins/*/*.dll | sed -n -e '/DLL Name:/s/^.*DLL Name: *//p' | sort | uniq)
    do \
        doskip=0
        for skip in ${skipdlls}
        do \
            test ${dll} = ${skip}.dll && doskip=1
            test ${dll} = ${skip}.DLL && doskip=1
        done
        test ${doskip} -eq 1 && continue
        test -f ${DESTDIR}/bin/${dll} && continue
        cp -v ${SYSROOT}/bin/${dll} ${DESTDIR}/bin || exit 1
        copied=$((copied + 1))
    done
done

echo "Check that all required DLL files are present and have matching versions"
python3 ${SRCDIR}/packaging/check_windows_dlls.py ${DESTDIR} ${skipdlls} || exit 1

cat > ${DESTDIR}/bin/qt.conf <<EOF
[Paths]
Plugins = ../qt6plugins
EOF

for f in ${DESTDIR}/bin/*.dll
do \
    ${SRCDIR}/packaging/sign.sh $f || exit 1
done

cp -v lammps-gui-v${VERSION}.pdf ${DESTDIR}/LAMMPS-GUI-Manual.pdf || exit 1
cp -v ${SRCDIR}/LICENSE ${DESTDIR}/LICENSE.txt
unix2dos ${DESTDIR}/LICENSE.txt
cp -v ${SRCDIR}/packaging/lammps-gui.nsis ${SRCDIR}/packaging/FileAssociation.nsh ${DESTDIR}
cp -v ${SRCDIR}/resources/lammps-gui.ico ${SRCDIR}/resources/icons/lammps-gui-banner.bmp ${DESTDIR}
revflag=$(git rev-parse --abbrev-ref HEAD)
pushd ${DESTDIR}
makensis -DMINGW="${SYSROOT}/bin/" -DVERSION="${VERSION}" -DBIT=64 -DLMPREV="${revflag}" \
         lammps-gui.nsis || exit 1
popd
