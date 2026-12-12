#!/bin/sh
set -eu
javac -J-Xmx128m -proc:none -d /work /src/clients/java/DocumentClient.java /checks/Harness.java
exec java -Xmx96m -XX:ActiveProcessorCount=1 -cp /work Harness
